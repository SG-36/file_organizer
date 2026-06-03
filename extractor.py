"""Extract human-readable text from files for classification."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
import base64
import csv
import json
import mimetypes
import os
import shutil

TEXT_EXTENSIONS = {
    ".txt",
    ".md",
    ".markdown",
    ".rst",
    ".log",
    ".csv",
    ".tsv",
    ".json",
    ".jsonl",
    ".xml",
    ".html",
    ".htm",
    ".yaml",
    ".yml",
    ".toml",
    ".ini",
    ".cfg",
    ".py",
    ".js",
    ".ts",
    ".jsx",
    ".tsx",
    ".rb",
    ".go",
    ".rs",
    ".java",
    ".kt",
    ".swift",
    ".c",
    ".h",
    ".cpp",
    ".hpp",
    ".cs",
    ".php",
    ".sh",
    ".bash",
    ".zsh",
    ".sql",
    ".r",
    ".tex",
    ".rtf",
}

IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".tiff", ".tif", ".heic"}


@dataclass(frozen=True)
class ExtractResult:
    path: Path
    text: str
    source: str  # plain_text, pdf, docx, image_ocr, image_vision, image_metadata, ...
    mime_type: str | None = None
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.error is None


def extract_text(path: str | Path, *, max_chars: int = 50_000) -> ExtractResult:
    """Read a file and return text suitable for LLM classification."""
    file_path = Path(path).expanduser().resolve()
    if not file_path.is_file():
        return ExtractResult(
            path=file_path,
            text="",
            source="unsupported",
            error=f"Not a file: {file_path}",
        )

    mime_type, _ = mimetypes.guess_type(file_path.name)
    suffix = file_path.suffix.lower()

    _handlers = [
        (lambda: _extract_pdf(file_path), "pdf"),
        (lambda: _extract_docx(file_path), "docx"),
        (lambda: _extract_image(file_path), None),
        (lambda: _extract_structured_text(file_path, suffix), "structured"),
        (lambda: _extract_plain_text(file_path), "plain_text"),
    ]

    for handler, default_source in _handlers:
        try:
            out = handler()
        except Exception as exc:  # noqa: BLE001 — surface per-file failures to caller
            return ExtractResult(
                path=file_path,
                text="",
                source=default_source or "unsupported",
                mime_type=mime_type,
                error=str(exc),
            )
        if out is None:
            continue
        if default_source is None:
            text, source = out
        else:
            text, source = out, default_source
        trimmed = _truncate(_label_document_body(text.strip(), source), max_chars)
        return ExtractResult(
            path=file_path,
            text=trimmed,
            source=source,
            mime_type=mime_type,
        )

    return ExtractResult(
        path=file_path,
        text=_fallback_description(file_path, mime_type),
        source="unsupported",
        mime_type=mime_type,
    )


def _label_document_body(text: str, source: str) -> str:
    if not text or text.startswith("=== "):
        return text
    labels = {
        "pdf": "PDF",
        "docx": "Word document",
        "plain_text": "text file",
        "structured": "structured data",
    }
    label = labels.get(source)
    if label:
        return f"=== 1. Document content ({label}) ===\n{text}"
    return text


def _truncate(text: str, max_chars: int) -> str:
    if len(text) <= max_chars:
        return text
    return text[: max_chars - 3] + "..."


def _extract_pdf(path: Path) -> str | None:
    if path.suffix.lower() != ".pdf":
        return None
    import pdfplumber

    parts: list[str] = []
    with pdfplumber.open(path) as pdf:
        for page in pdf.pages:
            page_text = page.extract_text() or ""
            if page_text.strip():
                parts.append(page_text)
    return "\n\n".join(parts) if parts else ""


def _extract_docx(path: Path) -> str | None:
    if path.suffix.lower() != ".docx":
        return None
    from docx import Document

    doc = Document(path)
    paragraphs = [p.text for p in doc.paragraphs if p.text.strip()]
    return "\n".join(paragraphs)


def _extract_image(path: Path) -> tuple[str, str] | None:
    if path.suffix.lower() not in IMAGE_EXTENSIONS:
        return None
    from PIL import Image

    _register_heif_opener()

    with Image.open(path) as img:
        exif = img.getexif()
        exif_lines = [f"EXIF {tag}: {value}" for tag, value in exif.items()] if exif else []

    ocr_text = _ocr_image(path)
    source = "image_metadata"
    sections: list[str] = []

    if ocr_text:
        source = "image_ocr"
        sections.extend(["=== 1. Document content (OCR) ===", ocr_text])
    elif _vision_ocr_enabled():
        vision_text = _extract_image_vision(path)
        if vision_text:
            source = "image_vision"
            sections.extend(["=== 1. Document content (vision OCR) ===", vision_text])
        else:
            sections.append("=== 1. Document content ===\n(No readable text in image.)")
    else:
        sections.append(
            "=== 1. Document content ===\n"
            "(No OCR text. Install tesseract: brew install tesseract.)"
        )

    sections.extend(
        [
            "",
            "=== 2. Title / filename ===",
            f"Original filename: {path.name}",
            "",
            "=== 3. Dates (image metadata) ===",
            *(exif_lines[:15] if exif_lines else ["(No EXIF dates.)"]),
        ]
    )

    return "\n".join(sections), source


def _register_heif_opener() -> None:
    try:
        from pillow_heif import register_heif_opener

        register_heif_opener()
    except ImportError:
        pass


def _tesseract_available() -> bool:
    return shutil.which("tesseract") is not None


def _ocr_image(path: Path) -> str:
    if not _tesseract_available():
        return ""
    try:
        import pytesseract
        from PIL import Image
    except ImportError:
        return ""

    try:
        with Image.open(path) as img:
            # iPhone photos are often MPO; pytesseract only accepts PNG/JPEG/etc.
            prepared = img.convert("RGB")
        return pytesseract.image_to_string(prepared).strip()
    except Exception:
        return ""


def _vision_ocr_enabled() -> bool:
    if os.environ.get("EXTRACTOR_USE_VISION", "1").lower() in {"0", "false", "no"}:
        return False
    return bool(os.environ.get("ANTHROPIC_API_KEY"))


def _extract_image_vision(path: Path) -> str:
    from anthropic import Anthropic

    media_type = mimetypes.guess_type(path.name)[0] or "image/jpeg"
    data = base64.standard_b64encode(path.read_bytes()).decode("ascii")
    model = os.environ.get("CLASSIFIER_MODEL", "claude-sonnet-4-6")
    client = Anthropic()
    response = client.messages.create(
        model=model,
        max_tokens=2048,
        messages=[
            {
                "role": "user",
                "content": [
                    {
                        "type": "image",
                        "source": {
                            "type": "base64",
                            "media_type": media_type,
                            "data": data,
                        },
                    },
                    {
                        "type": "text",
                        "text": (
                            "Transcribe all visible text in this image for document filing. "
                            "Include titles, headers, course names, and formulas. "
                            "Return plain text only."
                        ),
                    },
                ],
            }
        ],
    )
    parts = [block.text for block in response.content if block.type == "text"]
    return "\n".join(parts).strip()


def _extract_structured_text(path: Path, suffix: str) -> str | None:
    if suffix == ".json":
        return _format_json(path.read_text(encoding="utf-8", errors="replace"))
    if suffix == ".jsonl":
        return _format_jsonl(path)
    if suffix in {".csv", ".tsv"}:
        return _format_delimited(path, delimiter="," if suffix == ".csv" else "\t")
    return None


def _extract_plain_text(path: Path) -> str | None:
    suffix = path.suffix.lower()
    mime_type, _ = mimetypes.guess_type(path.name)
    if suffix not in TEXT_EXTENSIONS and not (mime_type and mime_type.startswith("text/")):
        return None
    raw = path.read_bytes()
    return _decode_bytes(raw)


def _decode_bytes(data: bytes) -> str:
    for encoding in ("utf-8", "utf-16", "latin-1"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def _format_json(raw: str) -> str:
    parsed = json.loads(raw)
    return json.dumps(parsed, indent=2, ensure_ascii=False)


def _format_jsonl(path: Path) -> str:
    lines: list[str] = []
    for line_no, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
        if not line.strip():
            continue
        try:
            obj = json.loads(line)
            lines.append(json.dumps(obj, ensure_ascii=False))
        except json.JSONDecodeError:
            lines.append(f"Line {line_no}: {line}")
    return "\n".join(lines)


def _format_delimited(path: Path, delimiter: str) -> str:
    text = path.read_text(encoding="utf-8", errors="replace")
    reader = csv.reader(text.splitlines(), delimiter=delimiter)
    rows = list(reader)
    if not rows:
        return ""
    header, *body = rows
    preview = body[:50]
    lines = [" | ".join(header)]
    lines.extend(" | ".join(row) for row in preview)
    if len(body) > 50:
        lines.append(f"... ({len(body) - 50} more rows)")
    return "\n".join(lines)


def _fallback_description(path: Path, mime_type: str | None) -> str:
    stat = path.stat()
    modified = datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d")
    return "\n".join(
        [
            "=== 1. Document content ===",
            "(No body text could be extracted.)",
            "",
            "=== 2. Title / filename ===",
            f"Original filename: {path.name}",
            "",
            "=== 3. Dates ===",
            f"File last modified: {modified}",
            "",
            f"Extension: {path.suffix or '(none)'}",
            f"MIME type: {mime_type or 'unknown'}",
        ]
    )
