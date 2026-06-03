#!/usr/bin/env python3
"""Organize files: extract → classify → move (dry-run by default)."""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

from classifier import ClassificationResult, Taxonomy, classify_file
from destination_override import build_classification_from_destination
from extractor import ExtractResult, extract_text
from file_ops import MoveLog, MoveResult, move_classified, move_folder_classified, undo
from folder_sample import sample_folder_text
from learned_taxonomy import load_taxonomy_with_learned, persist_learned_category

DEFAULT_TAXONOMY_CANDIDATES = ("taxonomy.yaml", "taxonomy.example.yaml")
SKIP_FILENAMES = {".DS_Store", ".localized", "Thumbs.db", "desktop.ini"}
SKIP_SUFFIXES = {
    ".dmg",
    ".pkg",
    ".app",
    ".iso",
    ".zip",
    ".tar",
    ".gz",
    ".bz2",
    ".xz",
    ".7z",
    ".exe",
    ".dll",
    ".so",
    ".dylib",
    ".mp4",
    ".mov",
    ".mkv",
    ".avi",
}
_SINCE_RE = re.compile(r"^(\d+)\s*([dmy])$", re.IGNORECASE)


@dataclass
class OrganizeResult:
    source: Path
    extracted: ExtractResult | None = None
    classification: ClassificationResult | None = None
    move: MoveResult | None = None
    error: str | None = None
    folder_file_count: int | None = None
    folder_sampled_count: int | None = None

    @property
    def ok(self) -> bool:
        return self.error is None and self.move is not None and self.move.ok


def resolve_taxonomy_path(explicit: str | None) -> Path:
    if explicit:
        path = Path(explicit).expanduser()
        if not path.is_file():
            raise FileNotFoundError(f"Taxonomy not found: {path}")
        return path.resolve()

    cwd = Path.cwd()
    for name in DEFAULT_TAXONOMY_CANDIDATES:
        candidate = cwd / name
        if candidate.is_file():
            return candidate.resolve()

    script_dir = Path(__file__).resolve().parent
    for name in DEFAULT_TAXONOMY_CANDIDATES:
        candidate = script_dir / name
        if candidate.is_file():
            return candidate.resolve()

    raise FileNotFoundError(
        "No taxonomy file found. Pass --taxonomy or create taxonomy.yaml "
        f"(tried: {', '.join(DEFAULT_TAXONOMY_CANDIDATES)})"
    )


def organize_file(
    path: str | Path,
    taxonomy_path: str | Path,
    *,
    dry_run: bool = True,
    log: MoveLog | None = None,
    classification: ClassificationResult | None = None,
    extracted: ExtractResult | None = None,
    learned_path: Path | None = None,
) -> OrganizeResult:
    """Extract, classify, and move (or dry-run) a single file."""
    source = Path(path).expanduser().resolve()

    if extracted is None:
        extracted = extract_text(source)
    if not extracted.ok:
        return OrganizeResult(
            source=source,
            extracted=extracted,
            error=extracted.error or "Extraction failed",
        )

    taxonomy = None
    if classification is None:
        taxonomy, learned_file = load_taxonomy_with_learned(
            taxonomy_path, learned_path=learned_path
        )
        try:
            classification = classify_file(source, extracted.text, taxonomy)
        except Exception as exc:  # noqa: BLE001 — surface API/parse errors to CLI
            return OrganizeResult(
                source=source,
                extracted=extracted,
                error=str(exc),
            )
    else:
        taxonomy, learned_file = load_taxonomy_with_learned(
            taxonomy_path, learned_path=learned_path
        )

    if classification.is_new_category and not dry_run:
        persist_learned_category(
            learned_file,
            classification.category_path,
            classification.new_category_description or classification.reason or "",
            taxonomy.root,
        )

    move = move_classified(source, classification, dry_run=dry_run, log=log)
    if not move.ok and not dry_run:
        return OrganizeResult(
            source=source,
            extracted=extracted,
            classification=classification,
            move=move,
            error=move.message,
        )

    return OrganizeResult(
        source=source,
        extracted=extracted,
        classification=classification,
        move=move,
    )


def organize_folder(
    path: str | Path,
    taxonomy_path: str | Path,
    *,
    dry_run: bool = True,
    log: MoveLog | None = None,
    classification: ClassificationResult | None = None,
    learned_path: Path | None = None,
    taxonomy_root: Path | None = None,
) -> OrganizeResult:
    """Classify from folder name + sampled files, then move the folder intact."""
    source = Path(path).expanduser().resolve()

    if not source.is_dir():
        return OrganizeResult(source=source, error=f"Not a directory: {source}")

    root = taxonomy_root
    if root is None:
        taxonomy, _ = load_taxonomy_with_learned(
            taxonomy_path, learned_path=learned_path
        )
        root = taxonomy.root

    if should_skip_folder(source, root):
        return OrganizeResult(
            source=source,
            error="Folder is under the organized Documents tree; skipped.",
        )

    sampled_text, file_count, sampled_count = sample_folder_text(
        source,
        skip_file=lambda p: should_skip_file(p, root),
    )
    extracted = ExtractResult(
        path=source,
        text=sampled_text,
        source="folder_sample",
    )

    taxonomy = None
    if classification is None:
        taxonomy, learned_file = load_taxonomy_with_learned(
            taxonomy_path, learned_path=learned_path
        )
        try:
            classification = classify_file(source, extracted.text, taxonomy)
        except Exception as exc:  # noqa: BLE001
            return OrganizeResult(
                source=source,
                extracted=extracted,
                error=str(exc),
            )
    else:
        taxonomy, learned_file = load_taxonomy_with_learned(
            taxonomy_path, learned_path=learned_path
        )

    classification = _classification_for_folder(classification, source.name)

    if classification.is_new_category and not dry_run:
        persist_learned_category(
            learned_file,
            classification.category_path,
            classification.new_category_description or classification.reason or "",
            taxonomy.root,
        )

    move = move_folder_classified(source, classification, dry_run=dry_run, log=log)
    if not move.ok and not dry_run:
        return OrganizeResult(
            source=source,
            extracted=extracted,
            classification=classification,
            move=move,
            error=move.message,
        )

    return OrganizeResult(
        source=source,
        extracted=extracted,
        classification=classification,
        move=move,
        folder_file_count=file_count,
        folder_sampled_count=sampled_count,
    )


def _classification_for_folder(
    classification: ClassificationResult,
    folder_name: str,
) -> ClassificationResult:
    """Keep the folder name; classification only picks the parent category."""
    return ClassificationResult(
        destination_dir=classification.destination_dir,
        filename=folder_name,
        category_path=classification.category_path,
        reason=classification.reason,
        is_new_category=classification.is_new_category,
        new_category_description=classification.new_category_description,
    )


def should_skip_folder(path: Path, taxonomy_root: Path) -> bool:
    if path.name.startswith("."):
        return True
    try:
        path.resolve().relative_to(taxonomy_root.resolve())
        return True
    except ValueError:
        return False


def print_plan(result: OrganizeResult) -> None:
    kind = "folder" if result.source.is_dir() else "file"
    print(f"\n{result.source.name} ({kind})")
    print(f"  from: {result.source}")
    if result.source.is_dir() and result.folder_file_count is not None:
        print(
            f"  contents: {result.folder_file_count} file(s), "
            f"{result.folder_sampled_count or 0} sampled for classification"
        )
    if result.error:
        print(f"  error: {result.error}")
        return
    if result.classification:
        c = result.classification
        if c.is_new_category:
            print(f"  category: {c.category_path} (NEW — will be saved to taxonomy.learned.yaml)")
            if c.new_category_description:
                print(f"  description: {c.new_category_description}")
        else:
            print(f"  category: {c.category_path}")
        if result.source.is_dir():
            print(f"  folder name: {c.filename} (unchanged)")
        else:
            print(f"  new name: {c.filename}")
        if c.reason:
            print(f"  reason: {c.reason}")
    if result.move:
        print(f"  → {result.move.message}")


def resolve_move_confirmation(
    result: OrganizeResult,
    taxonomy: Taxonomy,
    *,
    use_dialog: bool = False,
    allow_new: bool = False,
) -> ClassificationResult | None:
    """Return classification to use (possibly user-overridden), or None to skip."""
    if result.error or not result.classification:
        return None
    if use_dialog:
        return _confirm_move_dialog(result, taxonomy, allow_new=allow_new)
    return _confirm_move_terminal(result, taxonomy, allow_new=allow_new)


def _confirm_move_terminal(
    result: OrganizeResult,
    taxonomy: Taxonomy,
    *,
    allow_new: bool,
) -> ClassificationResult | None:
    c = result.classification
    assert c is not None
    dest = c.destination_path
    if c.is_new_category and not allow_new:
        print(f"\n  NEW folder: {c.category_path}")
        if c.new_category_description:
            print(f"  {c.new_category_description}")
    print(f"\n  Suggested: {dest}")
    print("  [y] move  [n] skip  [c] custom destination")
    answer = input("> ").strip().lower()
    if answer in {"y", "yes"}:
        return c
    if answer in {"c", "custom"}:
        return _prompt_custom_destination(
            c, taxonomy, is_folder=result.source.is_dir()
        )
    return None


def _prompt_custom_destination(
    suggested: ClassificationResult,
    taxonomy: Taxonomy,
    *,
    is_folder: bool = False,
) -> ClassificationResult | None:
    print(
        "\n  Enter destination under",
        taxonomy.root,
        "— examples:",
        "  College/Fall 2024/STAT 110/my-paper.pdf",
        "  Tax/2024-w2.pdf",
        "  or a full path",
        sep="\n",
    )
    raw = input("  Destination: ").strip()
    if not raw:
        return None
    try:
        return build_classification_from_destination(
            raw, taxonomy, suggested, is_folder=is_folder
        )
    except ValueError as exc:
        print(f"  Invalid: {exc}")
        return None


def _confirm_move_dialog(
    result: OrganizeResult,
    taxonomy: Taxonomy,
    *,
    allow_new: bool,
) -> ClassificationResult | None:
    """macOS dialog: Move, Custom destination, or Cancel."""
    c = result.classification
    assert c is not None
    prefix = "NEW — " if c.is_new_category and not allow_new else ""
    lines = [
        result.source.name,
        "",
        f"{prefix}Category: {c.category_path}",
        f"File: {c.filename}",
        "",
        str(c.destination_path),
    ]
    msg_expr = " & return & ".join(f'"{_escape_applescript(line)}"' for line in lines)
    script = (
        f"set r to display dialog {msg_expr} with title \"File Organizer\" "
        'buttons {"Cancel", "Custom", "Move"} default button "Move"\n'
        "return button returned of r"
    )
    proc = subprocess.run(
        ["osascript", "-e", script],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        return None
    choice = proc.stdout.strip()
    if choice == "Move":
        return c
    if choice == "Custom":
        return _prompt_custom_destination_dialog(
            c, taxonomy, is_folder=result.source.is_dir()
        )
    return None


def _prompt_custom_destination_dialog(
    suggested: ClassificationResult,
    taxonomy: Taxonomy,
    *,
    is_folder: bool = False,
) -> ClassificationResult | None:
    default = f"{suggested.category_path}/{suggested.filename}"
    hint = (
        f"Path under {taxonomy.root} — e.g. College/Fall 2024/CS 124/paper.pdf"
    )
    script = (
        f'text returned of (display dialog "{_escape_applescript(hint)}" '
        f'with title "Custom destination" '
        f'default answer "{_escape_applescript(default)}" '
        'buttons {"Cancel", "OK"} default button "OK")'
    )
    proc = subprocess.run(
        ["osascript", "-e", script],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        return None
    raw = proc.stdout.strip()
    if not raw:
        return None
    try:
        return build_classification_from_destination(
            raw, taxonomy, suggested, is_folder=is_folder
        )
    except ValueError:
        notify_macos("File Organizer", "Invalid destination path")
        return None


def notify_macos(title: str, message: str) -> None:
    subprocess.run(
        [
            "osascript",
            "-e",
            f'display notification "{_escape_applescript(message)}" '
            f'with title "{_escape_applescript(title)}"',
        ],
        check=False,
    )


def _escape_applescript(text: str) -> str:
    return text.replace("\\", "\\\\").replace('"', '\\"')


def parse_since(value: str) -> float:
    """Parse a duration like 2y, 6m, 90d into seconds."""
    match = _SINCE_RE.match(value.strip())
    if not match:
        raise ValueError(f"Invalid --since value {value!r}. Use e.g. 2y, 6m, 90d.")
    amount = int(match.group(1))
    unit = match.group(2).lower()
    if unit == "d":
        return amount * 86400
    if unit == "m":
        return amount * 30 * 86400
    if unit == "y":
        return amount * 365 * 86400
    raise ValueError(f"Unknown duration unit: {unit}")


def collect_scan_files(
    roots: list[Path],
    *,
    since_seconds: float,
    taxonomy_root: Path,
    max_files: int,
) -> list[Path]:
    """Find files under roots modified within since_seconds, newest first."""
    cutoff = time.time() - since_seconds
    found: list[Path] = []

    for root in roots:
        root = root.expanduser().resolve()
        if not root.is_dir():
            continue
        for path in root.rglob("*"):
            if not path.is_file():
                continue
            if should_skip_file(path, taxonomy_root):
                continue
            try:
                if path.stat().st_mtime < cutoff:
                    continue
            except OSError:
                continue
            found.append(path)
            if max_files > 0 and len(found) >= max_files:
                break
        if max_files > 0 and len(found) >= max_files:
            break

    found.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return found


def should_skip_file(path: Path, taxonomy_root: Path) -> bool:
    if path.name in SKIP_FILENAMES or path.name.startswith("."):
        return True
    if path.suffix.lower() in SKIP_SUFFIXES:
        return True
    try:
        path.resolve().relative_to(taxonomy_root.resolve())
        return True
    except ValueError:
        return False


def apply_destination_override(
    result: OrganizeResult,
    taxonomy: Taxonomy,
    *,
    to: str | None = None,
    category: str | None = None,
    filename: str | None = None,
    is_folder: bool = False,
) -> OrganizeResult:
    if not result.classification or result.error:
        return result
    if not any([to, category, filename]):
        return result
    dest = to
    if category or filename:
        cat = category or result.classification.category_path
        fn = filename or result.classification.filename
        dest = f"{cat}/{fn}"
    assert dest is not None
    try:
        updated = build_classification_from_destination(
            dest, taxonomy, result.classification, is_folder=is_folder
        )
    except ValueError as exc:
        return OrganizeResult(source=result.source, error=str(exc))
    if is_folder:
        updated = _classification_for_folder(updated, result.source.name)
    return OrganizeResult(
        source=result.source,
        extracted=result.extracted,
        classification=updated,
        move=result.move,
        folder_file_count=result.folder_file_count,
        folder_sampled_count=result.folder_sampled_count,
    )


def _organize_preview(
    path: Path,
    taxonomy_path: Path,
    *,
    log: MoveLog,
    learned_path: Path | None,
    taxonomy_root: Path,
) -> OrganizeResult:
    if path.is_dir():
        return organize_folder(
            path,
            taxonomy_path,
            dry_run=True,
            log=log,
            learned_path=learned_path,
            taxonomy_root=taxonomy_root,
        )
    return organize_file(path, taxonomy_path, dry_run=True, log=log, learned_path=learned_path)


def _organize_execute(
    path: Path,
    taxonomy_path: Path,
    *,
    dry_run: bool,
    log: MoveLog,
    classification: ClassificationResult,
    extracted: ExtractResult | None,
    learned_path: Path | None,
    taxonomy_root: Path,
) -> OrganizeResult:
    if path.is_dir():
        return organize_folder(
            path,
            taxonomy_path,
            dry_run=dry_run,
            log=log,
            classification=classification,
            learned_path=learned_path,
            taxonomy_root=taxonomy_root,
        )
    return organize_file(
        path,
        taxonomy_path,
        dry_run=dry_run,
        log=log,
        classification=classification,
        extracted=extracted,
        learned_path=learned_path,
    )


def process_paths(
    paths: list[Path],
    taxonomy_path: Path,
    *,
    dry_run: bool,
    log: MoveLog,
    auto_yes: bool,
    allow_new: bool,
    use_dialog: bool,
    notify: bool,
    quiet: bool,
    learned_path: Path | None = None,
    to: str | None = None,
    category: str | None = None,
    filename: str | None = None,
) -> int:
    exit_code = 0
    total = len(paths)
    taxonomy, learned_file = load_taxonomy_with_learned(
        taxonomy_path, learned_path=learned_path
    )
    if learned_path is None:
        learned_path = learned_file
    has_cli_override = bool(to or category or filename)

    for index, item_path in enumerate(paths, start=1):
        if total > 1 and not quiet:
            print(f"\n[{index}/{total}]", end="")

        if not item_path.exists():
            if not quiet:
                print(f"\n{item_path.name}\n  error: path does not exist")
            exit_code = 1
            continue

        is_folder = item_path.is_dir()
        preview = _organize_preview(
            item_path,
            taxonomy_path,
            log=log,
            learned_path=learned_path,
            taxonomy_root=taxonomy.root,
        )
        preview = apply_destination_override(
            preview,
            taxonomy,
            to=to,
            category=category,
            filename=filename,
            is_folder=is_folder,
        )
        if not quiet:
            print_plan(preview)
            if has_cli_override and preview.classification:
                print("  (using --to / --category / --filename override)")

        if preview.error:
            exit_code = 1
            if notify or use_dialog:
                notify_macos("File Organizer", f"Error: {preview.error}")
            continue

        if dry_run:
            if not quiet:
                print("  (dry run — pass --execute to move)")
            continue

        if preview.classification.is_new_category and auto_yes and not allow_new:
            if not quiet:
                print("  skipped (new category — remove --yes or add --allow-new)")
            continue

        if has_cli_override:
            chosen = preview.classification
        elif auto_yes:
            chosen = preview.classification
        else:
            chosen = resolve_move_confirmation(
                preview, taxonomy, use_dialog=use_dialog, allow_new=allow_new
            )
        if chosen is None:
            if not quiet:
                print("  skipped")
            continue

        executed = _organize_execute(
            item_path,
            taxonomy_path,
            dry_run=False,
            log=log,
            classification=chosen,
            extracted=preview.extracted,
            learned_path=learned_path,
            taxonomy_root=taxonomy.root,
        )
        if not quiet:
            print_plan(executed)
        if executed.error or not executed.move or not executed.move.executed:
            exit_code = 1
            if notify or use_dialog:
                notify_macos("File Organizer", executed.error or "Move failed")
        elif notify or use_dialog:
            notify_macos("File Organizer", f"Moved to {executed.move.destination}")

    return exit_code


def run_undo(count: int, log_path: str | Path | None) -> int:
    move_log = MoveLog(log_path) if log_path else MoveLog()
    result = undo(log=move_log, count=count)
    for entry in result.restored:
        print(f"Restored: {entry.destination} → {entry.source}")
    for msg in result.skipped:
        print(f"Skipped: {msg}")
    for msg in result.errors:
        print(f"Error: {msg}", file=sys.stderr)
    if not result.restored and not result.errors and not result.skipped:
        print("Nothing to undo.")
    return 0 if result.ok else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Organize files with Claude (dry-run by default). "
            "Pass a folder path to move it intact; use --scan to organize files inside a folder."
        ),
    )
    parser.add_argument(
        "files",
        nargs="*",
        type=Path,
        help="Files or folders to organize (folders move intact)",
    )
    parser.add_argument(
        "--taxonomy",
        "-t",
        help="Path to taxonomy YAML (default: taxonomy.yaml in cwd or project)",
    )
    parser.add_argument(
        "--execute",
        action="store_true",
        help="Actually move files (default is preview only)",
    )
    parser.add_argument(
        "--yes",
        "-y",
        action="store_true",
        help="Skip confirmation prompts when using --execute",
    )
    parser.add_argument(
        "--dialog",
        action="store_true",
        help="Use a macOS dialog to confirm moves (for Finder Quick Actions)",
    )
    parser.add_argument(
        "--notify",
        action="store_true",
        help="Show a macOS notification after each file (use with --execute)",
    )
    parser.add_argument(
        "--undo",
        action="store_true",
        help="Undo the last move(s) instead of organizing files",
    )
    parser.add_argument(
        "--undo-count",
        type=int,
        default=1,
        metavar="N",
        help="Number of moves to undo (default: 1)",
    )
    parser.add_argument(
        "--log",
        type=Path,
        help="Move log path (default: ~/.file_organizer/move_log.jsonl)",
    )
    parser.add_argument(
        "--scan",
        action="append",
        metavar="DIR",
        dest="scan_dirs",
        help="Recursively scan folder(s) for files to organize (use with --since)",
    )
    parser.add_argument(
        "--since",
        default="2y",
        metavar="DURATION",
        help="Only files modified within this period when using --scan (default: 2y)",
    )
    parser.add_argument(
        "--max-files",
        type=int,
        default=200,
        metavar="N",
        help="Max files per --scan run, 0 = no limit (default: 200)",
    )
    parser.add_argument(
        "--allow-new",
        action="store_true",
        help="Allow creating new categories without extra prompt (use with --yes)",
    )
    parser.add_argument(
        "--to",
        metavar="DEST",
        help="Override destination: category/path/file.ext or full path under Documents",
    )
    parser.add_argument(
        "--category",
        metavar="PATH",
        help="Override category_path only (use with optional --filename)",
    )
    parser.add_argument(
        "--filename",
        metavar="NAME",
        help="Override filename only (use with optional --category)",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    log = MoveLog(args.log) if args.log else MoveLog()

    if args.undo:
        return run_undo(args.undo_count, args.log)

    if not args.files and not args.scan_dirs:
        parser.error("Provide file(s), --scan DIR, or use --undo")

    try:
        taxonomy_path = resolve_taxonomy_path(args.taxonomy)
    except FileNotFoundError as exc:
        print(exc, file=sys.stderr)
        return 1

    if args.dialog and not args.execute:
        parser.error("--dialog requires --execute")

    dry_run = not args.execute
    use_dialog = args.dialog
    quiet = use_dialog and not sys.stdout.isatty()

    if args.scan_dirs and args.execute and not args.yes and not args.dialog:
        parser.error(
            "Batch --scan with --execute requires --yes (auto-approve) "
            "or --dialog (confirm each file). Without --execute, only previews."
        )

    if args.scan_dirs:
        try:
            since_seconds = parse_since(args.since)
        except ValueError as exc:
            print(exc, file=sys.stderr)
            return 1
        taxonomy, learned_file = load_taxonomy_with_learned(taxonomy_path)
        scan_roots = [Path(d) for d in args.scan_dirs]
        files = collect_scan_files(
            scan_roots,
            since_seconds=since_seconds,
            taxonomy_root=taxonomy.root,
            max_files=args.max_files,
        )
        if not quiet:
            roots = ", ".join(str(r.expanduser()) for r in scan_roots)
            print(
                f"Scanning {roots} — modified in last {args.since}, "
                f"found {len(files)} file(s)"
                + (f" (cap {args.max_files})" if args.max_files else "")
            )
        if not files:
            print("No matching files.")
            return 0
    else:
        paths = [Path(f).expanduser().resolve() for f in args.files]
        learned_file = None

    return process_paths(
        paths,
        taxonomy_path,
        dry_run=dry_run,
        log=log,
        auto_yes=args.yes,
        allow_new=args.allow_new,
        use_dialog=use_dialog,
        notify=args.notify,
        quiet=quiet,
        learned_path=learned_file,
        to=args.to,
        category=args.category,
        filename=args.filename,
    )


if __name__ == "__main__":
    raise SystemExit(main())
