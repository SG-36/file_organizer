from pathlib import Path

import yaml

from disk_categories import filter_disk_categories, path_conflicts_with_explicit, scan_disk_categories
from classifier import explicit_paths_from_config
from learned_taxonomy import load_taxonomy_with_learned


def test_scan_finds_leaf_folders_only(tmp_path: Path) -> None:
    root = tmp_path / "Documents"
    (root / "Visa").mkdir(parents=True)
    (root / "Personal" / "Travel").mkdir(parents=True)
    (root / "College" / "Fall 2024" / "CS 101").mkdir(parents=True)

    found = {c.path for c in scan_disk_categories(root)}
    assert "Visa" in found
    assert "Personal/Travel" in found
    assert "College/Fall 2024/CS 101" in found
    assert "College" not in found
    assert "College/Fall 2024" not in found
    assert "Personal" not in found


def test_scan_skips_hidden_and_excluded(tmp_path: Path) -> None:
    root = tmp_path / "Documents"
    root.mkdir()
    (root / ".hidden").mkdir()
    (root / "node_modules" / "pkg").mkdir(parents=True)
    (root / "Keep").mkdir()

    found = {c.path for c in scan_disk_categories(root)}
    assert found == {"Keep"}


def test_scan_respects_max_depth(tmp_path: Path) -> None:
    root = tmp_path / "Documents"
    (root / "a" / "b" / "c" / "d").mkdir(parents=True)

    shallow = {c.path for c in scan_disk_categories(root, max_depth=2)}
    deep = {c.path for c in scan_disk_categories(root, max_depth=5)}
    assert shallow == set()
    assert deep == {"a/b/c/d"}


def test_load_taxonomy_with_learned_merges_disk(tmp_path: Path) -> None:
    root = tmp_path / "Documents"
    (root / "Archive" / "2023").mkdir(parents=True)
    base = tmp_path / "taxonomy.yaml"
    base.write_text(
        yaml.dump(
            {
                "root": str(root),
                "scan_existing_folders": True,
                "categories": [{"path": "Tax", "description": "Tax docs"}],
            }
        ),
        encoding="utf-8",
    )

    taxonomy, _ = load_taxonomy_with_learned(base)
    assert "Tax" in taxonomy.category_paths
    assert "Archive/2023" in taxonomy.category_paths
    tax = next(c for c in taxonomy.categories if c.path == "Tax")
    assert tax.description == "Tax docs"
    archive = next(c for c in taxonomy.categories if c.path == "Archive/2023")
    assert "auto-discovered" in archive.description


def test_explicit_yaml_beats_disk_scan(tmp_path: Path) -> None:
    root = tmp_path / "Documents"
    (root / "Tax").mkdir(parents=True)
    (root / "Tax" / "2024").mkdir()
    base = tmp_path / "taxonomy.yaml"
    base.write_text(
        yaml.dump(
            {
                "root": str(root),
                "scan_existing_folders": True,
                "categories": [
                    {
                        "path": "Tax",
                        "description": "Official tax filing documents",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    taxonomy, _ = load_taxonomy_with_learned(base)
    tax = next(c for c in taxonomy.categories if c.path == "Tax")
    assert tax.description == "Official tax filing documents"
    assert "Tax/2024" not in taxonomy.category_paths


def test_explicit_blocks_nested_disk_paths(tmp_path: Path) -> None:
    explicit = frozenset({"Resumes and Cover Letters/Resumes"})
    assert path_conflicts_with_explicit("Resumes and Cover Letters/Resumes/drafts", explicit)
    assert path_conflicts_with_explicit("Resumes and Cover Letters", explicit)

    from disk_categories import DISK_CATEGORY_DESCRIPTION
    from classifier import Category

    disk = [
        Category(path="Resumes and Cover Letters/Resumes/drafts", description=DISK_CATEGORY_DESCRIPTION),
        Category(path="Personal/Notes", description=DISK_CATEGORY_DESCRIPTION),
    ]
    kept = filter_disk_categories(disk, explicit)
    assert [c.path for c in kept] == ["Personal/Notes"]


def test_explicit_college_class_beats_disk_scan(tmp_path: Path) -> None:
    root = tmp_path / "Documents"
    (root / "College" / "Fall 2024" / "CS 101").mkdir(parents=True)
    base = tmp_path / "taxonomy.yaml"
    data = {
        "root": str(root),
        "scan_existing_folders": True,
        "college": {
            "base": "College",
            "semesters": [
                {
                    "name": "Fall 2024",
                    "classes": ["CS 101 Introduction to CS"],
                }
            ],
        },
        "categories": [{"path": "Tax", "description": "Tax"}],
    }
    base.write_text(yaml.dump(data), encoding="utf-8")
    explicit = explicit_paths_from_config(data)
    assert "College/Fall 2024/CS 101" in explicit

    taxonomy, _ = load_taxonomy_with_learned(base)
    cs = next(c for c in taxonomy.categories if c.path == "College/Fall 2024/CS 101")
    assert "Introduction to CS" in cs.description
    assert "auto-discovered" not in cs.description
