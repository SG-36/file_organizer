"""Discover leaf folders under the taxonomy root for classification."""

from __future__ import annotations

from pathlib import Path
import os

from classifier import Category, _normalize_category_path

DEFAULT_SCAN_MAX_DEPTH = 4
DEFAULT_EXCLUDE_DIR_NAMES = frozenset(
    {".Trash", ".git", "Library", "node_modules", "__pycache__"}
)
DISK_CATEGORY_DESCRIPTION = (
    "Existing folder on disk (auto-discovered). Use when the document clearly belongs here."
)


def path_conflicts_with_explicit(path: str, explicit_paths: frozenset[str]) -> bool:
    """True if path equals, extends, or is a parent prefix of an explicit YAML path."""
    normalized = _normalize_category_path(path)
    for explicit in explicit_paths:
        if normalized == explicit:
            return True
        if normalized.startswith(f"{explicit}/"):
            return True
        if explicit.startswith(f"{normalized}/"):
            return True
    return False


def filter_disk_categories(
    categories: list[Category],
    explicit_paths: frozenset[str],
) -> list[Category]:
    """Drop disk categories that overlap explicit taxonomy paths."""
    if not explicit_paths:
        return categories
    return [
        category
        for category in categories
        if not path_conflicts_with_explicit(category.path, explicit_paths)
    ]


def scan_disk_categories(
    root: Path,
    *,
    max_depth: int = DEFAULT_SCAN_MAX_DEPTH,
    exclude_names: frozenset[str] | None = None,
) -> list[Category]:
    """Return leaf directories under root as categories (relative paths)."""
    root = root.expanduser().resolve()
    if not root.is_dir():
        return []

    exclude = exclude_names or DEFAULT_EXCLUDE_DIR_NAMES
    if max_depth < 1:
        return []

    results: list[Category] = []
    for dirpath, dirnames, _ in os.walk(root, topdown=True):
        dirnames[:] = [
            name
            for name in dirnames
            if not name.startswith(".") and name not in exclude
        ]
        current = Path(dirpath)
        try:
            rel = current.relative_to(root)
        except ValueError:
            continue
        if rel == Path("."):
            continue
        if len(rel.parts) > max_depth:
            dirnames.clear()
            continue
        if not dirnames:
            results.append(
                Category(
                    path=_normalize_category_path(str(rel)),
                    description=DISK_CATEGORY_DESCRIPTION,
                )
            )
    return results


def exclude_names_from_config(raw: dict) -> frozenset[str]:
    """Build exclude set from taxonomy YAML scan_exclude list."""
    extra = raw.get("scan_exclude") or []
    if not isinstance(extra, list):
        return DEFAULT_EXCLUDE_DIR_NAMES
    names = {str(name).strip() for name in extra if str(name).strip()}
    return DEFAULT_EXCLUDE_DIR_NAMES | names
