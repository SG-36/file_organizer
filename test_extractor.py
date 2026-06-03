import json
from pathlib import Path

import pytest

from extractor import extract_text


@pytest.fixture
def sample_dir(tmp_path: Path) -> Path:
    (sample_dir := tmp_path / "samples").mkdir()
    (sample_dir / "note.txt").write_text("Quarterly budget spreadsheet draft", encoding="utf-8")
    (sample_dir / "data.json").write_text(
        json.dumps({"title": "Invoice #1042", "vendor": "Acme Corp"}),
        encoding="utf-8",
    )
    (sample_dir / "sheet.csv").write_text("name,amount\nWidget,9.99\n", encoding="utf-8")
    return sample_dir


def test_extract_plain_text(sample_dir: Path) -> None:
    result = extract_text(sample_dir / "note.txt")
    assert result.ok
    assert result.source == "plain_text"
    assert "budget" in result.text.lower()


def test_extract_json(sample_dir: Path) -> None:
    result = extract_text(sample_dir / "data.json")
    assert result.ok
    assert result.source == "structured"
    assert "Invoice #1042" in result.text
    assert "Acme Corp" in result.text


def test_extract_csv(sample_dir: Path) -> None:
    result = extract_text(sample_dir / "sheet.csv")
    assert result.ok
    assert result.source == "structured"
    assert "Widget" in result.text
    assert "9.99" in result.text


def test_missing_file(tmp_path: Path) -> None:
    result = extract_text(tmp_path / "nope.bin")
    assert not result.ok
    assert "Not a file" in (result.error or "")


def test_binary_fallback(tmp_path: Path) -> None:
    binary = tmp_path / "unknown.xyz"
    binary.write_bytes(b"\x00\x01\x02\xff")
    result = extract_text(binary)
    assert result.ok
    assert result.source == "unsupported"
    assert "unknown.xyz" in result.text
    assert "document content" in result.text.lower()
    assert "filename" in result.text.lower()


def test_extract_image_uses_ocr(tmp_path: Path, monkeypatch) -> None:
    from PIL import Image

    image = tmp_path / "cheatsheet.jpg"
    Image.new("RGB", (200, 80), color="white").save(image)

    monkeypatch.setattr("extractor._tesseract_available", lambda: True)
    monkeypatch.setattr(
        "extractor._ocr_image",
        lambda _path: "ECON 1745 Corporate Finance\nMidterm cheat sheet",
    )
    monkeypatch.setattr("extractor._vision_ocr_enabled", lambda: False)

    result = extract_text(image)
    assert result.ok
    assert result.source == "image_ocr"
    assert "Corporate Finance" in result.text
    assert "ECON 1745" in result.text


def test_truncation(tmp_path: Path) -> None:
    big = tmp_path / "big.txt"
    big.write_text("x" * 1000, encoding="utf-8")
    result = extract_text(big, max_chars=100)
    assert result.ok
    assert len(result.text) == 100
    assert result.text.endswith("...")
