from pathlib import Path

import pytest

from classifier import ClassificationResult
from file_ops import MoveLog, move_classified, move_to, undo


@pytest.fixture
def log_path(tmp_path: Path) -> Path:
    return tmp_path / "move_log.jsonl"


@pytest.fixture
def move_log(log_path: Path) -> MoveLog:
    return MoveLog(log_path)


def test_dry_run_does_not_move(tmp_path: Path, move_log: MoveLog) -> None:
    source = tmp_path / "paper.docx"
    source.write_text("hello", encoding="utf-8")
    dest = tmp_path / "out" / "paper-renamed.docx"

    result = move_to(source, dest, dry_run=True, log=move_log)

    assert result.dry_run
    assert not result.executed
    assert source.exists()
    assert not dest.exists()
    assert "DRY RUN" in result.message
    assert len(move_log.read_all()) == 1


def test_move_file(tmp_path: Path, move_log: MoveLog) -> None:
    source = tmp_path / "paper.docx"
    source.write_text("hello", encoding="utf-8")
    dest = tmp_path / "College" / "Spring 2026" / "HDS 3338" / "paper.docx"

    result = move_to(source, dest, dry_run=False, log=move_log)

    assert result.executed
    assert not source.exists()
    assert dest.exists()
    assert dest.read_text(encoding="utf-8") == "hello"


def test_conflict_gets_suffix(tmp_path: Path, move_log: MoveLog) -> None:
    dest_dir = tmp_path / "dest"
    dest_dir.mkdir()
    (dest_dir / "file.pdf").write_text("existing", encoding="utf-8")

    source = tmp_path / "file.pdf"
    source.write_text("new", encoding="utf-8")

    result = move_to(source, dest_dir / "file.pdf", log=move_log)

    assert result.destination.name == "file (1).pdf"
    assert result.destination.read_text(encoding="utf-8") == "new"


def test_move_classified(tmp_path: Path, move_log: MoveLog) -> None:
    source = tmp_path / "download.pdf"
    source.write_bytes(b"%PDF")
    classification = ClassificationResult(
        destination_dir=tmp_path / "Tax",
        filename="2024-w2.pdf",
        category_path="Tax",
        reason="W-2",
    )

    result = move_classified(source, classification, log=move_log)

    assert result.executed
    assert (tmp_path / "Tax" / "2024-w2.pdf").exists()


def test_undo_restores_file(tmp_path: Path, move_log: MoveLog) -> None:
    source = tmp_path / "a.txt"
    source.write_text("data", encoding="utf-8")
    dest = tmp_path / "b" / "a.txt"

    move_to(source, dest, log=move_log)
    assert not source.exists()
    assert dest.exists()

    undo_result = undo(log=move_log, count=1)

    assert undo_result.ok
    assert len(undo_result.restored) == 1
    assert source.exists()
    assert source.read_text(encoding="utf-8") == "data"
    assert not dest.exists()


def test_undo_skips_dry_run(tmp_path: Path, move_log: MoveLog) -> None:
    source = tmp_path / "a.txt"
    source.write_text("data", encoding="utf-8")
    move_to(source, tmp_path / "b.txt", dry_run=True, log=move_log)

    undo_result = undo(log=move_log, count=1)

    assert undo_result.ok
    assert len(undo_result.restored) == 0
    assert source.exists()
