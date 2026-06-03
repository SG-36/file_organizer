from pathlib import Path

import yaml

from classifier import classify_text
from learned_taxonomy import (
    load_taxonomy_with_learned,
    persist_learned_category,
)
from unittest.mock import MagicMock


def test_merge_learned_categories(tmp_path: Path) -> None:
    base = tmp_path / "taxonomy.yaml"
    base.write_text(
        yaml.dump(
            {
                "root": str(tmp_path / "Documents"),
                "categories": [{"path": "Tax", "description": "Tax docs"}],
            }
        ),
        encoding="utf-8",
    )
    learned = tmp_path / "taxonomy.learned.yaml"
    learned.write_text(
        yaml.dump(
            {
                "categories": [
                    {
                        "path": "Projects/Startup",
                        "description": "Startup project files",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )

    taxonomy, _ = load_taxonomy_with_learned(base, learned_path=learned)
    assert "Tax" in taxonomy.category_paths
    assert "Projects/Startup" in taxonomy.category_paths


def test_persist_learned_category(tmp_path: Path) -> None:
    root = tmp_path / "Documents"
    root.mkdir()
    learned = tmp_path / "taxonomy.learned.yaml"

    persist_learned_category(
        learned,
        "Personal/Travel",
        "Flight and hotel confirmations",
        root,
    )

    data = yaml.safe_load(learned.read_text(encoding="utf-8"))
    paths = [c["path"] for c in data["categories"]]
    assert "Personal/Travel" in paths
    assert (root / "Personal" / "Travel").is_dir()


def test_classify_new_category_mocked(tmp_path: Path) -> None:
    base = tmp_path / "taxonomy.yaml"
    root = tmp_path / "Documents"
    root.mkdir()
    base.write_text(
        yaml.dump(
            {
                "root": str(root),
                "categories": [{"path": "Tax", "description": "Tax"}],
            }
        ),
        encoding="utf-8",
    )
    taxonomy, _ = load_taxonomy_with_learned(base)

    mock_client = MagicMock()
    mock_client.messages.create.return_value = MagicMock(
        content=[
            MagicMock(
                type="text",
                text=(
                    '{"match": "new", "category_path": "Personal/Travel", '
                    '"description": "Travel receipts", '
                    '"filename": "2025-01-flight.pdf", "reason": "Flight confirmation"}'
                ),
            )
        ]
    )

    result = classify_text("flight.pdf", "Delta confirmation", taxonomy, client=mock_client)
    assert result.is_new_category
    assert result.category_path == "Personal/Travel"
    assert result.destination_path == root / "Personal/Travel" / "2025-01-flight.pdf"
