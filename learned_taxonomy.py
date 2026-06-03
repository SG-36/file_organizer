"""Persist and merge user-approved categories beyond the base taxonomy."""

from __future__ import annotations

from pathlib import Path
import os
import yaml

from disk_categories import (
    DEFAULT_SCAN_MAX_DEPTH,
    exclude_names_from_config,
    filter_disk_categories,
    scan_disk_categories,
)
from classifier import (
    Category,
    Taxonomy,
    _dedupe_categories,
    _normalize_category_path,
    _validate_new_category_path,
    explicit_paths_from_config,
    load_taxonomy,
)

LEARNED_FILENAME = "taxonomy.learned.yaml"


def learned_path_for_base(base_taxonomy_path: str | Path) -> Path:
    base = Path(base_taxonomy_path).expanduser().resolve()
    return base.parent / LEARNED_FILENAME


def load_taxonomy_with_learned(
    base_taxonomy_path: str | Path,
    *,
    learned_path: str | Path | None = None,
) -> tuple[Taxonomy, Path]:
    """Load base taxonomy.yaml merged with learned and optional disk folders."""
    config_path = Path(base_taxonomy_path).expanduser().resolve()
    raw = _read_taxonomy_config(config_path)
    base = load_taxonomy(config_path)
    explicit_paths = explicit_paths_from_config(raw)
    learned_file = Path(learned_path or learned_path_for_base(base_taxonomy_path)).expanduser()
    learned_categories = _load_learned_categories(learned_file, base.root)
    disk_categories = _disk_categories_from_config(raw, base.root, explicit_paths)
    merged = _merge_categories_with_explicit_precedence(
        base.categories,
        learned_categories,
        disk_categories,
        explicit_paths,
    )
    return Taxonomy(root=base.root, categories=tuple(merged), guidance=base.guidance), learned_file


def _read_taxonomy_config(config_path: Path) -> dict:
    if not config_path.is_file():
        return {}
    data = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
    return data if isinstance(data, dict) else {}


def _disk_categories_from_config(
    raw: dict,
    root: Path,
    explicit_paths: frozenset[str],
) -> list[Category]:
    if not raw.get("scan_existing_folders"):
        return []
    max_depth = int(raw.get("scan_max_depth", DEFAULT_SCAN_MAX_DEPTH))
    scanned = scan_disk_categories(
        root,
        max_depth=max_depth,
        exclude_names=exclude_names_from_config(raw),
    )
    return filter_disk_categories(scanned, explicit_paths)


def _merge_categories_with_explicit_precedence(
    base_categories: tuple[Category, ...] | list[Category],
    learned_categories: list[Category],
    disk_categories: list[Category],
    explicit_paths: frozenset[str],
) -> list[Category]:
    """YAML-defined paths keep their descriptions; disk scan cannot override them."""
    explicit = [c for c in base_categories if c.path in explicit_paths]
    other_base = [c for c in base_categories if c.path not in explicit_paths]
    return _dedupe_categories(explicit + other_base + learned_categories + disk_categories)


def persist_learned_category(
    learned_path: Path,
    category_path: str,
    description: str,
    root: Path,
) -> None:
    """Append a new category to taxonomy.learned.yaml and create its folder."""
    category_path = _validate_new_category_path(category_path, root)
    description = description.strip() or category_path
    learned_path = learned_path.expanduser()
    learned_path.parent.mkdir(parents=True, exist_ok=True)

    data: dict = {"root": str(root), "categories": []}
    if learned_path.is_file():
        loaded = yaml.safe_load(learned_path.read_text(encoding="utf-8")) or {}
        if isinstance(loaded, dict):
            data = loaded
    categories = data.get("categories") or []
    if not isinstance(categories, list):
        categories = []

    paths = {
        _normalize_category_path(str(entry.get("path", entry)))
        for entry in categories
        if isinstance(entry, dict) and entry.get("path")
    }
    if category_path not in paths:
        categories.append({"path": category_path, "description": description})
    data["root"] = str(root)
    data["categories"] = categories

    learned_path.write_text(
        yaml.safe_dump(data, sort_keys=False, allow_unicode=True),
        encoding="utf-8",
    )
    (root / category_path).mkdir(parents=True, exist_ok=True)


def _load_learned_categories(learned_path: Path, root: Path) -> list[Category]:
    if not learned_path.is_file():
        return []
    data = yaml.safe_load(learned_path.read_text(encoding="utf-8")) or {}
    categories: list[Category] = []
    for entry in data.get("categories", []):
        if isinstance(entry, dict) and entry.get("path"):
            categories.append(
                Category(
                    path=_normalize_category_path(str(entry["path"])),
                    description=str(entry.get("description", "")).strip(),
                )
            )
    file_root = data.get("root")
    if file_root:
        resolved = Path(os.path.expanduser(file_root)).resolve()
        if resolved != root.resolve():
            raise ValueError(
                f"{learned_path} root {resolved} does not match base taxonomy root {root}"
            )
    return categories
