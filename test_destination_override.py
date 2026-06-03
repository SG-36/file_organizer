from pathlib import Path

import pytest

from classifier import ClassificationResult, Taxonomy, Category
from destination_override import (
    build_classification_from_destination,
    parse_destination_input,
)


@pytest.fixture
def taxonomy(tmp_path: Path) -> Taxonomy:
    root = tmp_path / "Documents"
    root.mkdir()
    return Taxonomy(
        root=root,
        categories=(
            Category(path="Tax", description="Tax"),
            Category(path="College/Fall 2024/STAT 110", description="Stat"),
        ),
    )


@pytest.fixture
def suggested(taxonomy: Taxonomy) -> ClassificationResult:
    return ClassificationResult(
        destination_dir=taxonomy.root / "College/Fall 2024/CS 109A",
        filename="photo.jpg",
        category_path="College/Fall 2024/CS 109A",
    )


def test_parse_relative_with_filename(taxonomy: Taxonomy, suggested: ClassificationResult) -> None:
    cat, name = parse_destination_input(
        "College/Fall 2024/STAT 110/paper.pdf", taxonomy.root, suggested
    )
    assert cat == "College/Fall 2024/STAT 110"
    assert name == "paper.pdf"


def test_parse_category_only_keeps_filename(
    taxonomy: Taxonomy, suggested: ClassificationResult
) -> None:
    cat, name = parse_destination_input("Tax", taxonomy.root, suggested)
    assert cat == "Tax"
    assert name == suggested.filename


def test_build_marks_unknown_as_new(taxonomy: Taxonomy, suggested: ClassificationResult) -> None:
    result = build_classification_from_destination(
        "Personal/Travel/trip.pdf", taxonomy, suggested
    )
    assert result.is_new_category
    assert result.category_path == "Personal/Travel"
    assert result.destination_path == taxonomy.root / "Personal/Travel/trip.pdf"


def test_build_existing_category(taxonomy: Taxonomy, suggested: ClassificationResult) -> None:
    result = build_classification_from_destination(
        "College/Fall 2024/STAT 110/final.pdf", taxonomy, suggested
    )
    assert not result.is_new_category
    assert result.category_path == "College/Fall 2024/STAT 110"
