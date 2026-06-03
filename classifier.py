"""Classify file content with Claude and map to a folder taxonomy."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
import json
import os
import re

import yaml
from anthropic import Anthropic

DEFAULT_MODEL = "claude-sonnet-4-6"


@dataclass(frozen=True)
class Category:
    path: str
    description: str


@dataclass(frozen=True)
class Taxonomy:
    root: Path
    categories: tuple[Category, ...]
    guidance: str | None = None

    @property
    def category_paths(self) -> frozenset[str]:
        return frozenset(c.path for c in self.categories)

    def format_for_prompt(self) -> str:
        lines = [f"Root directory: {self.root}"]
        if self.guidance:
            lines.extend(["", "Classification rules:", self.guidance])

        college, other = _split_college_categories(self.categories)
        lines.append("")
        if college:
            lines.append(
                "College (category_path uses class code only: College/<Semester>/<Code>):"
            )
            for semester, semester_cats in college:
                lines.append(f"  {semester}:")
                for cat in semester_cats:
                    lines.append(f"    - {cat.path}: {cat.description}")
        if other:
            lines.append("")
            lines.append("Known categories (use category_path exactly):")
            for cat in other:
                lines.append(f"- {cat.path}: {cat.description}")
        lines.extend(
            [
                "",
                "If nothing fits well, return match \"new\" with a new path under the root "
                "(e.g. Personal/Travel, Projects/Internship) and a short description.",
            ]
        )
        return "\n".join(lines)


@dataclass(frozen=True)
class ClassificationResult:
    destination_dir: Path
    filename: str
    category_path: str
    reason: str | None = None
    is_new_category: bool = False
    new_category_description: str | None = None

    @property
    def destination_path(self) -> Path:
        return self.destination_dir / self.filename

    @property
    def ok(self) -> bool:
        return bool(self.filename) and bool(self.category_path)


def load_taxonomy(path: str | Path) -> Taxonomy:
    """Load taxonomy from YAML or JSON."""
    config_path = Path(path).expanduser().resolve()
    raw = config_path.read_text(encoding="utf-8")
    if config_path.suffix.lower() in {".yaml", ".yml"}:
        data = yaml.safe_load(raw)
    else:
        data = json.loads(raw)

    root = Path(os.path.expanduser(data["root"])).resolve()
    categories: list[Category] = []
    categories.extend(_categories_from_college(data.get("college"), root))
    for entry in data.get("categories", []):
        categories.append(
            Category(
                path=_normalize_category_path(entry["path"]),
                description=str(entry.get("description", "")).strip(),
            )
        )
    if not categories:
        raise ValueError(f"No categories defined in {config_path}")

    deduped = _dedupe_categories(categories)
    guidance = data.get("guidance")
    guidance_str = str(guidance).strip() if guidance else None
    return Taxonomy(root=root, categories=tuple(deduped), guidance=guidance_str)


def classify_text(
    original_filename: str,
    text: str,
    taxonomy: Taxonomy,
    *,
    source_path: str | Path | None = None,
    client: Anthropic | None = None,
    model: str | None = None,
) -> ClassificationResult:
    """Ask Claude to pick a category and filename."""
    api = client or Anthropic()
    model_name = model or os.environ.get("CLASSIFIER_MODEL", DEFAULT_MODEL)

    response = api.messages.create(
        model=model_name,
        max_tokens=1024,
        system=_system_prompt(),
        messages=[
            {
                "role": "user",
                "content": _user_prompt(
                    original_filename, text, taxonomy, source_path=source_path
                ),
            }
        ],
    )

    raw = _text_from_response(response)
    payload = _parse_classification_json(raw)
    return _build_result(payload, taxonomy, original_filename)


def classify_file(
    path: str | Path,
    text: str,
    taxonomy: Taxonomy,
    **kwargs,
) -> ClassificationResult:
    """Classify using filename, dates, and extracted content together."""
    file_path = Path(path).expanduser().resolve()
    return classify_text(
        file_path.name, text, taxonomy, source_path=file_path, **kwargs
    )


def _system_prompt() -> str:
    return (
        "You organize files on macOS. Use all available evidence together: (1) document "
        "content — PDF/DOCX text, OCR, vision; (2) title — original filename; "
        "(3) dates — in the body, filename, file modified time, or image EXIF. "
        "When signals agree, be confident. When they conflict, prefer the document "
        "content for subject/course, but use dates from the most specific source "
        "(due dates in the body > EXIF > file modified). For college, pick semester "
        "from the best date evidence and class from course codes/topics in content "
        "and filename. Prefer an existing category when it fits. Only use match "
        "\"new\" when no listed category is reasonable. Respond with JSON only — "
        "no markdown fences, no extra keys."
    )


def _user_prompt(
    original_filename: str,
    text: str,
    taxonomy: Taxonomy,
    *,
    source_path: str | Path | None = None,
) -> str:
    content_preview = text.strip() or "(no extractable text)"
    title_section = _format_title_section(original_filename)
    dates_section = _format_dates_section(original_filename, source_path)
    folder_note = ""
    if source_path is not None and Path(source_path).expanduser().is_dir():
        folder_note = (
            "\nThis is a FOLDER to move intact (not a single file). "
            "Pick category_path only; the folder name stays as-is.\n"
        )
    return (
        "Use content, title, and dates together to classify.\n"
        f"{folder_note}\n"
        "=== 1. Document content ===\n"
        f"{content_preview}\n\n"
        "=== 2. Title / filename ===\n"
        f"{title_section}\n\n"
        "=== 3. Dates ===\n"
        f"{dates_section}\n\n"
        f"Taxonomy:\n{taxonomy.format_for_prompt()}\n\n"
        "Return JSON with one of these shapes:\n"
        "Existing category:\n"
        '{"match": "existing", "category_path": "<path from list>", '
        '"filename": "...", "reason": "..."}\n'
        "New category (only if nothing listed fits):\n"
        '{"match": "new", "category_path": "<new path under root>", '
        '"description": "<what belongs here>", "filename": "...", "reason": "..."}\n'
        "Propose a clear filename using YYYY-MM-DD when you have a reliable date. "
        "For college, use existing semester/class paths when possible "
        "(e.g. College/Fall 2024/ECON 1745)."
    )


_FILENAME_DATE_RE = re.compile(
    r"(\d{4})[-_.]?(\d{2})[-_.]?(\d{2})|(\d{4})[-_.]?(\d{2})|(\d{4})"
)


def _format_title_section(filename: str) -> str:
    stem = Path(filename).stem.replace("_", " ").replace("-", " ")
    return f"Original filename: {filename}\nReadable title: {stem}"


def _format_dates_section(
    filename: str, source_path: str | Path | None
) -> str:
    lines: list[str] = []

    for match in _FILENAME_DATE_RE.finditer(filename):
        groups = match.groups()
        if groups[0]:
            lines.append(f"Date in filename: {groups[0]}-{groups[1]}-{groups[2]}")
        elif groups[3]:
            lines.append(f"Month in filename: {groups[3]}-{groups[4]}")
        elif groups[5]:
            lines.append(f"Year in filename: {groups[5]}")

    if source_path:
        path = Path(source_path).expanduser().resolve()
        try:
            modified = datetime.fromtimestamp(
                path.stat().st_mtime, tz=timezone.utc
            ).strftime("%Y-%m-%d")
            lines.append(f"File last modified: {modified}")
        except OSError:
            pass

    if not lines:
        lines.append("(No dates parsed from filename or file metadata.)")
    lines.append(
        "Also use any dates mentioned in the document content section above."
    )
    return "\n".join(lines)


def _text_from_response(response) -> str:
    parts: list[str] = []
    for block in response.content:
        if block.type == "text":
            parts.append(block.text)
    return "\n".join(parts).strip()


def _parse_classification_json(raw: str) -> dict:
    cleaned = raw.strip()
    fence = re.search(r"```(?:json)?\s*([\s\S]*?)\s*```", cleaned)
    if fence:
        cleaned = fence.group(1).strip()
    try:
        payload = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Classifier returned invalid JSON: {raw!r}") from exc
    if not isinstance(payload, dict):
        raise ValueError("Classifier JSON must be an object")
    return payload


def _build_result(
    payload: dict,
    taxonomy: Taxonomy,
    original_filename: str,
) -> ClassificationResult:
    category_path = _normalize_category_path(str(payload.get("category_path", "")))
    filename = _sanitize_filename(str(payload.get("filename", "")), original_filename)
    reason = payload.get("reason")
    reason_str = str(reason).strip() if reason else None
    match = str(payload.get("match", "existing")).strip().lower()

    if match == "new":
        category_path = _validate_new_category_path(category_path, taxonomy.root)
        description = str(payload.get("description", reason_str or category_path)).strip()
        return ClassificationResult(
            destination_dir=(taxonomy.root / category_path).resolve(),
            filename=filename,
            category_path=category_path,
            reason=reason_str,
            is_new_category=True,
            new_category_description=description,
        )

    if category_path not in taxonomy.category_paths:
        raise ValueError(
            f"Unknown category_path {category_path!r}. "
            f"Use match \"new\" to propose a folder, or pick one of "
            f"{len(taxonomy.category_paths)} known paths."
        )

    return ClassificationResult(
        destination_dir=(taxonomy.root / category_path).resolve(),
        filename=filename,
        category_path=category_path,
        reason=reason_str,
        is_new_category=False,
    )


def _normalize_category_path(path: str) -> str:
    normalized = path.strip().strip("/").replace("\\", "/")
    return normalized


_MAX_CATEGORY_DEPTH = 4
_INVALID_CATEGORY_PATH_RE = re.compile(r"\.\.|^/|[:*?\"<>|]")


def _validate_new_category_path(path: str, root: Path) -> str:
    normalized = _normalize_category_path(path)
    if not normalized:
        raise ValueError("category_path cannot be empty")
    if _INVALID_CATEGORY_PATH_RE.search(normalized):
        raise ValueError(f"Invalid category_path: {path!r}")
    if len(normalized.split("/")) > _MAX_CATEGORY_DEPTH:
        raise ValueError(f"category_path too deep (max {_MAX_CATEGORY_DEPTH} levels)")
    destination = (root / normalized).resolve()
    if not str(destination).startswith(str(root.resolve())):
        raise ValueError(f"category_path must stay under {root}")
    return normalized


def _split_college_categories(
    categories: tuple[Category, ...] | list[Category],
) -> tuple[list[tuple[str, list[Category]]], list[Category]]:
    """Group College/<Semester>/<Class> paths by semester, preserving YAML order."""
    semester_order: list[str] = []
    by_semester: dict[str, list[Category]] = {}
    other: list[Category] = []

    for cat in categories:
        parts = cat.path.split("/", 2)
        if len(parts) == 3 and parts[0] == "College":
            semester = parts[1]
            if semester not in by_semester:
                semester_order.append(semester)
                by_semester[semester] = []
            by_semester[semester].append(cat)
        else:
            other.append(cat)

    college = [(semester, by_semester[semester]) for semester in semester_order]
    return college, other


def _dedupe_categories(categories: list[Category]) -> list[Category]:
    seen: set[str] = set()
    result: list[Category] = []
    for cat in categories:
        if cat.path in seen:
            continue
        seen.add(cat.path)
        result.append(cat)
    return result


def explicit_paths_from_config(data: dict) -> frozenset[str]:
    """Paths declared in taxonomy YAML (categories + college class lists only)."""
    paths: set[str] = set()
    for entry in data.get("categories", []) or []:
        if isinstance(entry, dict) and entry.get("path"):
            paths.add(_normalize_category_path(str(entry["path"])))

    college = data.get("college")
    if not isinstance(college, dict):
        return frozenset(paths)

    base = _normalize_category_path(college.get("base", "College"))
    for semester in college.get("semesters", []) or []:
        if not isinstance(semester, dict):
            continue
        name = str(semester.get("name", "")).strip()
        if not name:
            continue
        semester_path = f"{base}/{name}"
        for entry in semester.get("classes", []) or []:
            code, _ = _parse_class_entry(entry)
            paths.add(_normalize_category_path(f"{semester_path}/{code}"))
    return frozenset(paths)


def _categories_from_college(college: dict | None, root: Path) -> list[Category]:
    if not college:
        return []

    base = _normalize_category_path(college.get("base", "College"))
    use_existing = bool(college.get("use_existing_folders", False))
    categories: list[Category] = []

    for semester in college.get("semesters", []):
        name = str(semester["name"]).strip()
        semester_path = f"{base}/{name}"
        date_window = _semester_date_window(semester, name)
        classes = _classes_for_semester(semester, root, semester_path, use_existing)

        for code, title in classes:
            class_path = f"{semester_path}/{code}"
            categories.append(
                Category(
                    path=class_path,
                    description=(
                        f"{title}. {name} semester — college coursework, lecture notes, "
                        f"assignments, syllabi, and exams. "
                        f"Use document dates to confirm semester ({date_window})."
                    ),
                )
            )

    return categories


_CLASS_CODE_RE = re.compile(r"^([A-Z][A-Z0-9]*\s+[\d]+[A-Z0-9]*)", re.IGNORECASE)


def _extract_class_code(text: str) -> str:
    """Pull course code (e.g. CS 124) from a code or 'CODE Title' string."""
    cleaned = _normalize_category_path(text)
    match = _CLASS_CODE_RE.match(cleaned)
    if match:
        return _normalize_class_code(match.group(1))
    return cleaned


def _normalize_class_code(code: str) -> str:
    """Normalize spacing/case for course codes (e.g. math 21a -> MATH 21A)."""
    cleaned = code.strip()
    parts = cleaned.split()
    if len(parts) >= 2 and parts[0].isalpha() and parts[1][:1].isdigit():
        return f"{parts[0].upper()} {' '.join(p.upper() for p in parts[1:])}"
    return cleaned.upper() if cleaned.isascii() and cleaned.isalpha() else cleaned


def _parse_class_entry(entry: str | dict) -> tuple[str, str]:
    """Return (folder_code, full_title) for a YAML class entry."""
    if isinstance(entry, dict):
        code = _extract_class_code(
            str(entry.get("code") or entry.get("folder") or entry.get("path") or "")
        )
        title = str(
            entry.get("title") or entry.get("name") or entry.get("description") or code
        ).strip()
        if not code:
            raise ValueError(f"Class entry missing code: {entry!r}")
        return code, title

    text = str(entry).strip()
    code = _extract_class_code(text)
    return code, text


def _classes_for_semester(
    semester: dict,
    root: Path,
    semester_path: str,
    use_existing: bool,
) -> list[tuple[str, str]]:
    ordered: list[tuple[str, str]] = []
    seen: set[str] = set()

    for entry in semester.get("classes", []):
        code, title = _parse_class_entry(entry)
        if code in seen:
            continue
        seen.add(code)
        ordered.append((code, title))

    if use_existing:
        semester_dir = root / semester_path
        if semester_dir.is_dir():
            for child in sorted(semester_dir.iterdir()):
                if child.is_dir() and not child.name.startswith("."):
                    code = _extract_class_code(child.name)
                    if code in seen:
                        continue
                    seen.add(code)
                    title = child.name if child.name != code else code
                    ordered.append((code, title))

    return ordered


def _semester_date_window(semester: dict, name: str) -> str:
    if semester.get("start") and semester.get("end"):
        return f"{semester['start']} through {semester['end']}"

    parsed = _parse_semester_name(name)
    if not parsed:
        return "infer from document content"
    term, year = parsed
    windows = {
        "fall": (f"{year}-08-01", f"{year}-12-31"),
        "spring": (f"{year}-01-01", f"{year}-05-31"),
        "summer": (f"{year}-06-01", f"{year}-07-31"),
        "winter": (f"{year}-01-01", f"{year}-01-31"),
    }
    start, end = windows.get(term, windows["fall"])
    return f"{start} through {end}"


def _parse_semester_name(name: str) -> tuple[str, int] | None:
    match = re.match(
        r"^(fall|spring|summer|winter)\s+(\d{4})$",
        name.strip(),
        flags=re.IGNORECASE,
    )
    if not match:
        return None
    return match.group(1).lower(), int(match.group(2))


def _sanitize_filename(name: str, original_filename: str) -> str:
    cleaned = name.strip().replace("/", "-").replace("\\", "-")
    cleaned = re.sub(r"[^\w.\- ()]", "-", cleaned)
    cleaned = re.sub(r"-{2,}", "-", cleaned).strip(" .-")
    if not cleaned or cleaned in {".", ".."}:
        cleaned = original_filename

    original_suffix = Path(original_filename).suffix
    if original_suffix and not Path(cleaned).suffix:
        cleaned = f"{cleaned}{original_suffix}"

    return cleaned[:200]
