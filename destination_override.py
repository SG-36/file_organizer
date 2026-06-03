"""Parse and build user-proposed move destinations."""

from __future__ import annotations

from pathlib import Path

from classifier import (
    ClassificationResult,
    Taxonomy,
    _sanitize_filename,
    _validate_new_category_path,
)


def build_classification_from_destination(
    destination: str,
    taxonomy: Taxonomy,
    suggested: ClassificationResult,
    *,
    manual_description: str = "Manual override",
    is_folder: bool = False,
) -> ClassificationResult:
    """Build a ClassificationResult from user text (full path or category/filename)."""
    category_path, filename = parse_destination_input(
        destination, taxonomy.root, suggested, is_folder=is_folder
    )
    category_path = _validate_new_category_path(category_path, taxonomy.root)
    filename = _sanitize_filename(filename, suggested.filename)

    is_new = category_path not in taxonomy.category_paths
    return ClassificationResult(
        destination_dir=(taxonomy.root / category_path).resolve(),
        filename=filename,
        category_path=category_path,
        reason=f"User override (was: {suggested.category_path})",
        is_new_category=is_new,
        new_category_description=manual_description if is_new else None,
    )


def parse_destination_input(
    text: str,
    root: Path,
    suggested: ClassificationResult,
    *,
    is_folder: bool = False,
) -> tuple[str, str]:
    """Parse user input into (category_path, filename)."""
    cleaned = text.strip().strip('"').strip("'")
    if not cleaned:
        raise ValueError("Destination cannot be empty")

    path = Path(cleaned).expanduser()
    root = root.expanduser().resolve()

    if path.is_absolute():
        path = path.resolve()
        try:
            relative = path.relative_to(root)
        except ValueError as exc:
            raise ValueError(f"Destination must be under {root}") from exc
        if relative.name:
            return str(relative.parent), relative.name
        raise ValueError("Destination must include a filename")

    normalized = cleaned.replace("\\", "/").strip("/")
    if "/" in normalized:
        parent, name = normalized.rsplit("/", 1)
        if is_folder or "." in name:
            return parent, name
        return normalized, suggested.filename

    return normalized, suggested.filename
