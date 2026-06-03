import json
from pathlib import Path
from unittest.mock import MagicMock

import pytest
import yaml

from classifier import (
    ClassificationResult,
    classify_text,
    load_taxonomy,
    _extract_class_code,
    _format_dates_section,
    _parse_classification_json,
    _sanitize_filename,
    _split_college_categories,
)

EXAMPLE_TAXONOMY = Path(__file__).resolve().parent / "taxonomy.example.yaml"


@pytest.fixture
def taxonomy_file(tmp_path: Path) -> Path:
    data = {
        "root": str(tmp_path / "Documents"),
        "categories": [
            {"path": "Work/Invoices", "description": "Business invoices"},
            {"path": "Personal/Misc", "description": "Other personal files"},
        ],
    }
    path = tmp_path / "taxonomy.yaml"
    path.write_text(yaml.dump(data), encoding="utf-8")
    return path


def test_load_taxonomy(taxonomy_file: Path) -> None:
    taxonomy = load_taxonomy(taxonomy_file)
    assert taxonomy.root.name == "Documents"
    assert taxonomy.category_paths == {"Work/Invoices", "Personal/Misc"}


def test_format_dates_section(tmp_path: Path) -> None:
    file = tmp_path / "2024-12-18_report.pdf"
    file.write_text("x", encoding="utf-8")
    section = _format_dates_section(file.name, file)
    assert "2024-12-18" in section
    assert "File last modified" in section


def test_parse_json_with_fence() -> None:
    raw = '```json\n{"category_path": "Work/Invoices", "filename": "a.pdf"}\n```'
    assert _parse_classification_json(raw)["filename"] == "a.pdf"


def test_sanitize_preserves_extension() -> None:
    assert _sanitize_filename("invoice acme", "scan.PDF").lower().endswith(".pdf")


def test_classify_text_mocked(taxonomy_file: Path) -> None:
    taxonomy = load_taxonomy(taxonomy_file)
    mock_client = MagicMock()
    mock_client.messages.create.return_value = MagicMock(
        content=[
            MagicMock(
                type="text",
                text=json.dumps(
                    {
                        "match": "existing",
                        "category_path": "Work/Invoices",
                        "filename": "2024-03-15_acme-invoice.pdf",
                        "reason": "Invoice from Acme Corp",
                    }
                ),
            )
        ]
    )

    result = classify_text(
        "IMG_0001.pdf",
        "Invoice #1042 from Acme Corp due March 15 2024",
        taxonomy,
        client=mock_client,
    )

    assert isinstance(result, ClassificationResult)
    assert result.category_path == "Work/Invoices"
    assert result.filename == "2024-03-15_acme-invoice.pdf"
    assert result.destination_path == taxonomy.root / "Work/Invoices" / result.filename
    assert result.reason == "Invoice from Acme Corp"


@pytest.mark.parametrize(
    ("raw", "code"),
    [
        ("CS 124 Algorithms and Data Structures", "CS 124"),
        ("MATH 21A Multivariable Calculus", "MATH 21A"),
        ("GENED 1188 Rise of the Machines", "GENED 1188"),
        ("CS 2821R Compositional AI systems", "CS 2821R"),
        ("CS 124", "CS 124"),
    ],
)
def test_extract_class_code(raw: str, code: str) -> None:
    assert _extract_class_code(raw) == code


def test_load_taxonomy_example_file() -> None:
    taxonomy = load_taxonomy(EXAMPLE_TAXONOMY)
    assert len(taxonomy.categories) >= 9
    assert "College/Spring 2025/CS 201" in taxonomy.category_paths
    assert "College/Fall 2024/CS 101" in taxonomy.category_paths
    assert "Visa" in taxonomy.category_paths
    assert "Work/Cover Letters" in taxonomy.category_paths

    college, other = _split_college_categories(taxonomy.categories)
    assert len(college) >= 2
    assert len(other) == 5
    prompt = taxonomy.format_for_prompt()
    assert "Spring 2025:" in prompt
    assert "College/Spring 2025/CS 201:" in prompt
    assert "Data Structures" in prompt


def test_college_expansion(tmp_path: Path) -> None:
    root = tmp_path / "Documents"
    semester_dir = root / "College" / "Fall 2024" / "CS 999"
    semester_dir.mkdir(parents=True)

    data = {
        "root": str(root),
        "college": {
            "base": "College",
            "use_existing_folders": True,
            "semesters": [
                {
                    "name": "Fall 2024",
                    "classes": ["CS 101"],
                }
            ],
        },
        "categories": [{"path": "Tax", "description": "Tax documents"}],
    }
    path = tmp_path / "taxonomy.yaml"
    path.write_text(yaml.dump(data), encoding="utf-8")

    taxonomy = load_taxonomy(path)
    assert "College/Fall 2024/CS 101" in taxonomy.category_paths
    assert "College/Fall 2024/CS 999" in taxonomy.category_paths
    assert "Tax" in taxonomy.category_paths
    prompt = taxonomy.format_for_prompt()
    assert "2024-08-01" in prompt
    assert "Fall 2024:" in prompt


def test_unknown_category_raises(taxonomy_file: Path) -> None:
    taxonomy = load_taxonomy(taxonomy_file)
    mock_client = MagicMock()
    mock_client.messages.create.return_value = MagicMock(
        content=[
            MagicMock(
                type="text",
                text=json.dumps(
                    {
                        "match": "existing",
                        "category_path": "Work/Unknown",
                        "filename": "file.pdf",
                        "reason": "n/a",
                    }
                ),
            )
        ]
    )

    with pytest.raises(ValueError, match="Unknown category_path"):
        classify_text("a.pdf", "content", taxonomy, client=mock_client)
