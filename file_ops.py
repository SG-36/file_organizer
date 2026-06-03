"""Safe file moves with dry-run mode and an append-only log for undo."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
import json
import shutil
import uuid

from classifier import ClassificationResult

DEFAULT_LOG_PATH = Path.home() / ".file_organizer" / "move_log.jsonl"


@dataclass(frozen=True)
class MoveEntry:
    id: str
    timestamp: str
    source: str
    destination: str
    dry_run: bool
    undone: bool = False

    @classmethod
    def from_dict(cls, data: dict) -> MoveEntry:
        return cls(
            id=data["id"],
            timestamp=data["timestamp"],
            source=data["source"],
            destination=data["destination"],
            dry_run=bool(data.get("dry_run", False)),
            undone=bool(data.get("undone", False)),
        )

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "timestamp": self.timestamp,
            "source": self.source,
            "destination": self.destination,
            "dry_run": self.dry_run,
            "undone": self.undone,
        }


@dataclass
class MoveResult:
    source: Path
    destination: Path
    dry_run: bool
    executed: bool
    log_id: str | None = None
    message: str = ""

    @property
    def ok(self) -> bool:
        return self.executed or self.dry_run


@dataclass
class UndoResult:
    restored: list[MoveEntry] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors


class MoveLog:
    """Append-only JSONL log of file moves."""

    def __init__(self, path: str | Path | None = None) -> None:
        self.path = Path(path or DEFAULT_LOG_PATH).expanduser()
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def append(self, entry: MoveEntry) -> None:
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry.to_dict()) + "\n")

    def read_all(self) -> list[MoveEntry]:
        if not self.path.exists():
            return []
        entries: list[MoveEntry] = []
        for line in self.path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                entries.append(MoveEntry.from_dict(json.loads(line)))
        return entries

    def mark_undone(self, entry_id: str) -> None:
        entries = self.read_all()
        updated = [
            MoveEntry(
                id=e.id,
                timestamp=e.timestamp,
                source=e.source,
                destination=e.destination,
                dry_run=e.dry_run,
                undone=True if e.id == entry_id else e.undone,
            )
            for e in entries
        ]
        with self.path.open("w", encoding="utf-8") as fh:
            for entry in updated:
                fh.write(json.dumps(entry.to_dict()) + "\n")


def move_to(
    source: str | Path,
    destination: str | Path,
    *,
    dry_run: bool = False,
    log: MoveLog | None = None,
) -> MoveResult:
    """Move source file to destination path (file may be renamed)."""
    src = Path(source).expanduser().resolve()
    dest = Path(destination).expanduser().resolve()

    if not src.is_file():
        return MoveResult(
            source=src,
            destination=dest,
            dry_run=dry_run,
            executed=False,
            message=f"Source is not a file: {src}",
        )

    if src == dest:
        return MoveResult(
            source=src,
            destination=dest,
            dry_run=dry_run,
            executed=False,
            message="Source and destination are the same; nothing to do.",
        )

    final_dest = _unique_destination(dest)
    entry_id = str(uuid.uuid4())
    timestamp = datetime.now(timezone.utc).isoformat()
    move_log = log or MoveLog()

    log_entry = MoveEntry(
        id=entry_id,
        timestamp=timestamp,
        source=str(src),
        destination=str(final_dest),
        dry_run=dry_run,
    )
    move_log.append(log_entry)

    if dry_run:
        suffix = ""
        if final_dest != dest:
            suffix = f" (destination exists; would use {final_dest.name})"
        return MoveResult(
            source=src,
            destination=final_dest,
            dry_run=True,
            executed=False,
            log_id=entry_id,
            message=f"DRY RUN: would move to {final_dest}{suffix}",
        )

    final_dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(src), str(final_dest))
    return MoveResult(
        source=src,
        destination=final_dest,
        dry_run=False,
        executed=True,
        log_id=entry_id,
        message=f"Moved to {final_dest}",
    )


def move_classified(
    source: str | Path,
    classification: ClassificationResult,
    *,
    dry_run: bool = False,
    log: MoveLog | None = None,
) -> MoveResult:
    """Move a file to the path suggested by classification."""
    return move_to(
        source,
        classification.destination_path,
        dry_run=dry_run,
        log=log,
    )


def move_folder_to(
    source: str | Path,
    destination: str | Path,
    *,
    dry_run: bool = False,
    log: MoveLog | None = None,
) -> MoveResult:
    """Move an entire directory to destination (folder keeps its name)."""
    src = Path(source).expanduser().resolve()
    dest = Path(destination).expanduser().resolve()

    if not src.is_dir():
        return MoveResult(
            source=src,
            destination=dest,
            dry_run=dry_run,
            executed=False,
            message=f"Source is not a directory: {src}",
        )

    if src == dest or _is_subpath(dest, src):
        return MoveResult(
            source=src,
            destination=dest,
            dry_run=dry_run,
            executed=False,
            message="Cannot move a folder into itself or a subdirectory.",
        )

    final_dest = _unique_destination(dest)
    entry_id = str(uuid.uuid4())
    timestamp = datetime.now(timezone.utc).isoformat()
    move_log = log or MoveLog()

    log_entry = MoveEntry(
        id=entry_id,
        timestamp=timestamp,
        source=str(src),
        destination=str(final_dest),
        dry_run=dry_run,
    )
    move_log.append(log_entry)

    if dry_run:
        suffix = ""
        if final_dest != dest:
            suffix = f" (destination exists; would use {final_dest.name})"
        return MoveResult(
            source=src,
            destination=final_dest,
            dry_run=True,
            executed=False,
            log_id=entry_id,
            message=f"DRY RUN: would move folder to {final_dest}{suffix}",
        )

    final_dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(src), str(final_dest))
    return MoveResult(
        source=src,
        destination=final_dest,
        dry_run=False,
        executed=True,
        log_id=entry_id,
        message=f"Moved folder to {final_dest}",
    )


def move_folder_classified(
    source: str | Path,
    classification: ClassificationResult,
    *,
    dry_run: bool = False,
    log: MoveLog | None = None,
) -> MoveResult:
    """Move a folder to category_path/folder_name under the taxonomy root."""
    return move_folder_to(
        source,
        classification.destination_path,
        dry_run=dry_run,
        log=log,
    )


def undo(
    *,
    log: MoveLog | None = None,
    count: int = 1,
) -> UndoResult:
    """Undo the last `count` executed (non-dry-run) moves."""
    move_log = log or MoveLog()
    entries = move_log.read_all()
    reversible = [
        e
        for e in reversed(entries)
        if not e.dry_run and not e.undone
    ]

    result = UndoResult()
    for entry in reversible[:count]:
        src = Path(entry.source)
        dest = Path(entry.destination)
        if not dest.exists():
            result.skipped.append(f"{entry.id}: destination missing ({dest})")
            continue
        if src.exists():
            result.errors.append(
                f"{entry.id}: cannot undo; original path already exists ({src})"
            )
            continue
        src.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(dest), str(src))
        move_log.mark_undone(entry.id)
        result.restored.append(entry)
    return result


def _unique_destination(path: Path) -> Path:
    if not path.exists():
        return path
    parent = path.parent
    stem = path.stem
    suffix = path.suffix
    for index in range(1, 10_000):
        candidate = parent / f"{stem} ({index}){suffix}"
        if not candidate.exists():
            return candidate
    raise FileExistsError(f"Could not find unique name for {path}")


def _is_subpath(path: Path, parent: Path) -> bool:
    try:
        path.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False
