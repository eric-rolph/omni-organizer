import json
from unittest.mock import patch

from mover import Mover


def test_dry_run_does_not_create_output_or_move_files(tmp_path):
    src = tmp_path / "source" / "notes.txt"
    src.parent.mkdir()
    src.write_text("keep me", encoding="utf-8")
    out_dir = tmp_path / "organized"

    mover = Mover(str(out_dir), use_symlinks=False)
    mover.move_file(src, "Documents", dry_run=True)
    mover.save_report(dry_run=True)

    assert src.exists()
    assert not out_dir.exists()
    assert mover.report["summary"] == {"Documents": 1}
    assert len(mover.report["moved_files"]) == 1


def test_move_mode_moves_file_and_writes_logs_and_report(tmp_path):
    src = tmp_path / "source" / "notes.txt"
    src.parent.mkdir()
    src.write_text("hello", encoding="utf-8")
    out_dir = tmp_path / "organized"

    mover = Mover(str(out_dir), use_symlinks=False)
    mover.move_file(src, "Documents", dry_run=False)
    mover.save_report(dry_run=False)

    dest = out_dir / "Documents" / "notes.txt"
    assert not src.exists()
    assert dest.read_text(encoding="utf-8") == "hello"
    assert "MOVE:" in mover.transaction_log.read_text(encoding="utf-8")

    saved = json.loads(mover.report_file.read_text(encoding="utf-8"))
    assert saved["summary"] == {"Documents": 1}
    assert saved["skipped_files"] == []


def test_filename_collision_appends_incrementing_counter(tmp_path):
    out_dir = tmp_path / "organized"
    mover = Mover(str(out_dir), use_symlinks=False)

    for idx in range(3):
        src = tmp_path / f"batch_{idx}" / "dup.txt"
        src.parent.mkdir()
        src.write_text(f"v{idx}", encoding="utf-8")
        mover.move_file(src, "Documents", dry_run=False)

    assert (out_dir / "Documents" / "dup.txt").read_text(encoding="utf-8") == "v0"
    assert (out_dir / "Documents" / "dup (1).txt").read_text(encoding="utf-8") == "v1"
    assert (out_dir / "Documents" / "dup (2).txt").read_text(encoding="utf-8") == "v2"


def test_symlink_mode_calls_symlink_with_resolved_source(tmp_path):
    src = tmp_path / "source.txt"
    src.write_text("data", encoding="utf-8")
    out_dir = tmp_path / "organized"

    mover = Mover(str(out_dir), use_symlinks=True)
    with patch("mover.os.symlink") as mock_symlink:
        mover.move_file(src, "Documents", dry_run=False)

    mock_symlink.assert_called_once_with(src.resolve(), out_dir / "Documents" / "source.txt")
    assert "SYMLINK:" in mover.transaction_log.read_text(encoding="utf-8")


def test_errors_are_recorded_in_skipped_files(tmp_path):
    src = tmp_path / "missing.txt"
    out_dir = tmp_path / "organized"

    mover = Mover(str(out_dir), use_symlinks=False)
    mover.move_file(src, "Documents", dry_run=False)

    assert mover.report["summary"] == {}
    assert len(mover.report["skipped_files"]) == 1
    assert mover.report["skipped_files"][0]["source"] == str(src)


def test_category_sanitization_blocks_path_traversal(tmp_path):
    src = tmp_path / "file.txt"
    src.write_text("safe", encoding="utf-8")
    out_dir = tmp_path / "organized"

    mover = Mover(str(out_dir), use_symlinks=False)
    mover.move_file(src, "../../escape", dry_run=False)

    dest = out_dir / "escape" / "file.txt"
    assert dest.exists()
    assert dest.resolve().parent.parent == out_dir.resolve()
