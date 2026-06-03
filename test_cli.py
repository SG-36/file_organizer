import time
from pathlib import Path
from unittest.mock import patch

import pytest
import yaml

from classifier import ClassificationResult
from cli import (
    collect_scan_files,
    organize_file,
    parse_since,
    resolve_taxonomy_path,
    should_skip_file,
    main,
)
from extractor import ExtractResult
from file_ops import MoveLog, MoveResult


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


@pytest.fixture
def sample_file(tmp_path: Path) -> Path:
    path = tmp_path / "invoice.pdf"
    path.write_text("Invoice from Acme", encoding="utf-8")
    return path


def test_parse_since() -> None:
    assert parse_since("2y") == 2 * 365 * 86400
    assert parse_since("90d") == 90 * 86400


def test_collect_scan_files(tmp_path: Path) -> None:
    old = tmp_path / "old.txt"
    old.write_text("old", encoding="utf-8")
    new = tmp_path / "new.pdf"
    new.write_text("new", encoding="utf-8")
    taxonomy_root = tmp_path / "Documents"
    taxonomy_root.mkdir()
    (taxonomy_root / "Tax" / "done.pdf").parent.mkdir(parents=True)
    (taxonomy_root / "Tax" / "done.pdf").write_text("done", encoding="utf-8")

    old_time = time.time() - (3 * 365 * 86400)
    new_time = time.time() - 86400
    import os

    os.utime(old, (old_time, old_time))
    os.utime(new, (new_time, new_time))

    files = collect_scan_files(
        [tmp_path],
        since_seconds=parse_since("2y"),
        taxonomy_root=taxonomy_root,
        max_files=0,
    )
    paths = {f.name for f in files}
    assert "new.pdf" in paths
    assert "old.txt" not in paths
    assert "done.pdf" not in paths


def test_should_skip_hidden_and_archives(tmp_path: Path) -> None:
    root = tmp_path / "Documents"
    root.mkdir()
    assert should_skip_file(tmp_path / ".hidden", root)
    assert should_skip_file(tmp_path / "movie.mp4", root)


def test_resolve_taxonomy_explicit(taxonomy_file: Path) -> None:
    assert resolve_taxonomy_path(str(taxonomy_file)) == taxonomy_file.resolve()


def test_organize_dry_run(sample_file: Path, taxonomy_file: Path, tmp_path: Path) -> None:
    classification = ClassificationResult(
        destination_dir=tmp_path / "Documents" / "Tax",
        filename="2024-acme-invoice.pdf",
        category_path="Tax",
        reason="Invoice",
    )
    extracted = ExtractResult(
        path=sample_file,
        text="Invoice from Acme",
        source="plain_text",
    )

    with (
        patch("cli.extract_text", return_value=extracted),
        patch("cli.classify_file", return_value=classification),
    ):
        result = organize_file(
            sample_file,
            taxonomy_file,
            dry_run=True,
            log=MoveLog(tmp_path / "log.jsonl"),
        )

    assert result.ok
    assert sample_file.exists()
    assert not classification.destination_path.exists()


def test_main_execute_with_yes(
    sample_file: Path, taxonomy_file: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dest_dir = tmp_path / "Documents" / "Tax"
    classification = ClassificationResult(
        destination_dir=dest_dir,
        filename="2024-acme.pdf",
        category_path="Tax",
    )
    extracted = ExtractResult(path=sample_file, text="Invoice", source="plain_text")

    with (
        patch("cli.extract_text", return_value=extracted),
        patch("cli.classify_file", return_value=classification),
    ):
        log = tmp_path / "move_log.jsonl"
        code = main(
            [
                str(sample_file),
                "--execute",
                "--yes",
                "-t",
                str(taxonomy_file),
                "--log",
                str(log),
            ]
        )

    assert code == 0
    assert not sample_file.exists()
    assert (dest_dir / "2024-acme.pdf").exists()


def test_confirm_move_dialog_accepts(
    monkeypatch: pytest.MonkeyPatch, taxonomy_file: Path
) -> None:
    from cli import OrganizeResult, _confirm_move_dialog
    from learned_taxonomy import load_taxonomy_with_learned

    taxonomy, _ = load_taxonomy_with_learned(taxonomy_file)
    result = OrganizeResult(
        source=Path("/tmp/paper.docx"),
        classification=ClassificationResult(
            destination_dir=taxonomy.root / "Tax",
            filename="2024-w2.pdf",
            category_path="Tax",
        ),
    )
    monkeypatch.setattr(
        "cli.subprocess.run",
        lambda *a, **k: type("P", (), {"returncode": 0, "stdout": "Move", "stderr": ""})(),
    )
    chosen = _confirm_move_dialog(result, taxonomy, allow_new=True)
    assert chosen is not None
    assert chosen.category_path == "Tax"


def test_main_default_is_dry_run(
    sample_file: Path, taxonomy_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    classification = ClassificationResult(
        destination_dir=Path("/tmp/Tax"),
        filename="x.pdf",
        category_path="Tax",
    )
    extracted = ExtractResult(path=sample_file, text="x", source="plain_text")
    monkeypatch.chdir(taxonomy_file.parent)

    with (
        patch("cli.extract_text", return_value=extracted),
        patch("cli.classify_file", return_value=classification),
    ):
        log = taxonomy_file.parent / "move_log.jsonl"
        code = main([str(sample_file), "--log", str(log)])

    assert code == 0
    assert sample_file.exists()
