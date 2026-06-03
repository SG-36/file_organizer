"""Sample text from files inside a folder for classification."""

from __future__ import annotations

from pathlib import Path

from extractor import extract_text

DEFAULT_MAX_FILES = 8
DEFAULT_MAX_CHARS = 16_000


def sample_folder_text(
    folder: Path,
    *,
    max_files: int = DEFAULT_MAX_FILES,
    max_chars: int = DEFAULT_MAX_CHARS,
    skip_file=None,
) -> tuple[str, int, int]:
    """
    Return (combined text, files_inside, files_sampled).

    skip_file: optional callable(path) -> bool; defaults to no filtering.
    """
    folder = folder.expanduser().resolve()
    if not folder.is_dir():
        return "", 0, 0

    skip = skip_file or (lambda _path: False)
    candidates: list[Path] = []
    for path in folder.rglob("*"):
        if not path.is_file() or skip(path):
            continue
        candidates.append(path)

    candidates.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    file_count = len(candidates)

    parts: list[str] = [f"Folder name: {folder.name}", f"Location: {folder}"]
    sampled = 0
    total_len = 0

    for path in candidates[:max_files]:
        result = extract_text(path)
        if not result.ok or not result.text.strip():
            continue
        chunk = f"--- {path.relative_to(folder)} ---\n{result.text.strip()}"
        if total_len + len(chunk) > max_chars:
            remaining = max_chars - total_len
            if remaining > 200:
                parts.append(chunk[:remaining] + "\n…")
            break
        parts.append(chunk)
        total_len += len(chunk)
        sampled += 1

    if sampled == 0:
        parts.append(
            "(No readable files sampled — classify from folder name and structure.)"
        )

    return "\n\n".join(parts), file_count, sampled
