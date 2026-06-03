from pathlib import Path
from unittest.mock import patch

import pytest
import yaml

from classifier import ClassificationResult
from cli import main, organize_folder, should_skip_folder
from destination_override import build_classification_from_destination
from file_ops import MoveLog, move_folder_classified, move_folder_to, undo
from folder_sample import sample_folder_text
from learned_taxonomy import load_taxonomy_with_learned


@pytest.fixture
def taxonomy_file(tmp_path: Path) -> Path:
    root = tmp_path / "Documents"
    data = {
        "root": str(root),
        "categories": [{"path": "Tax", "description": "Tax documents"}],
    }
    path = tmp_path / "taxonomy.yaml"
    path.write_text(yaml.dump(data), encoding="utf-8")
    return path


def test_move_folder(tmp_path: Path) -> None:
    source = tmp_path / "ProjectX"
    source.mkdir()
    (source / "notes.txt").write_text("notes", encoding="utf-8")
    dest = tmp_path / "Documents" / "Tax" / "ProjectX"
    log = MoveLog(tmp_path / "log.jsonl")

    result = move_folder_to(source, dest, log=log)

    assert result.executed
    assert not source.exists()
    assert dest.is_dir()
    assert (dest / "notes.txt").read_text(encoding="utf-8") == "notes"


def test_undo_restores_folder(tmp_path: Path) -> None:
    source = tmp_path / "Bundle"
    source.mkdir()
    (source / "a.txt").write_text("data", encoding="utf-8")
    dest = tmp_path / "out" / "Bundle"
    log = MoveLog(tmp_path / "log.jsonl")

    move_folder_to(source, dest, log=log)
    undo_result = undo(log=log, count=1)

    assert undo_result.ok
    assert source.is_dir()
    assert (source / "a.txt").exists()
    assert not dest.exists()


def test_sample_folder_text(tmp_path: Path) -> None:
    folder = tmp_path / "MyFolder"
    folder.mkdir()
    (folder / "readme.txt").write_text("hello project", encoding="utf-8")

    text, file_count, sampled = sample_folder_text(folder)

    assert file_count == 1
    assert sampled == 1
    assert "hello project" in text
    assert "MyFolder" in text


def test_organize_folder_dry_run(taxonomy_file: Path, tmp_path: Path) -> None:
    folder = tmp_path / "W2_Forms"
    folder.mkdir()
    (folder / "w2.pdf").write_bytes(b"%PDF")

    classification = ClassificationResult(
        destination_dir=tmp_path / "Documents" / "Tax",
        filename="renamed-by-model",
        category_path="Tax",
        reason="W-2 forms",
    )

    with patch("cli.classify_file", return_value=classification):
        result = organize_folder(
            folder,
            taxonomy_file,
            dry_run=True,
            log=MoveLog(tmp_path / "log.jsonl"),
        )

    assert result.ok
    assert result.classification is not None
    assert result.classification.filename == "W2_Forms"
    assert folder.exists()


def test_main_moves_folder_with_yes(
    taxonomy_file: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = tmp_path / "TaxForms"
    folder.mkdir()
    (folder / "doc.txt").write_text("tax", encoding="utf-8")

    classification = ClassificationResult(
        destination_dir=tmp_path / "Documents" / "Tax",
        filename="ignored",
        category_path="Tax",
    )

    with patch("cli.classify_file", return_value=classification):
        code = main(
            [
                str(folder),
                "--execute",
                "--yes",
                "-t",
                str(taxonomy_file),
                "--log",
                str(tmp_path / "log.jsonl"),
            ]
        )

    assert code == 0
    assert not folder.exists()
    assert (tmp_path / "Documents" / "Tax" / "TaxForms" / "doc.txt").exists()


def test_folder_destination_override(taxonomy_file: Path, tmp_path: Path) -> None:
    taxonomy, _ = load_taxonomy_with_learned(taxonomy_file)
    suggested = ClassificationResult(
        destination_dir=taxonomy.root / "Tax",
        filename="MyBundle",
        category_path="Tax",
    )
    updated = build_classification_from_destination(
        "Tax/MyBundle",
        taxonomy,
        suggested,
        is_folder=True,
    )
    assert updated.category_path == "Tax"
    assert updated.filename == "MyBundle"


def test_should_skip_folder_under_documents(tmp_path: Path) -> None:
    root = tmp_path / "Documents"
    root.mkdir()
    inside = root / "Tax" / "2024"
    inside.mkdir(parents=True)
    assert should_skip_folder(inside, root)
