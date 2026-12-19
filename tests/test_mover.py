import hashlib
import json
import os
from unittest.mock import patch

import pytest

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
    assert mover.report["mode"] == "move"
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
    assert saved["mode"] == "move"
    assert saved["summary"] == {"Documents": 1}
    assert saved["skipped_files"] == []
    assert saved["moved_files"][0]["mode"] == "move"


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
    assert mover.report["mode"] == "symlink"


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


def test_skip_duplicates_sha256_streaming_and_reporting(tmp_path):
    content = b"A" * 10000 + b"B" * 10000
    f1 = tmp_path / "dir1" / "first.txt"
    f2 = tmp_path / "dir2" / "copy.txt"
    f3 = tmp_path / "dir2" / "unique.txt"
    f1.parent.mkdir()
    f2.parent.mkdir()
    f1.write_bytes(content)
    f2.write_bytes(content)
    f3.write_bytes(b"different content")

    assert Mover.compute_sha256(f1, chunk_size=128) == hashlib.sha256(content).hexdigest()

    out_dir = tmp_path / "organized"
    mover = Mover(str(out_dir), use_symlinks=False, skip_duplicates=True)
    mover.move_file(f1, "Documents", dry_run=False)
    mover.move_file(f2, "Documents", dry_run=False)
    mover.move_file(f3, "Documents", dry_run=False)

    assert (out_dir / "Documents" / "first.txt").exists()
    assert not (out_dir / "Documents" / "copy.txt").exists()
    assert f2.exists()  # Duplicate was skipped, untouched
    assert (out_dir / "Documents" / "unique.txt").exists()
    assert mover.report["summary"] == {"Documents": 2}
    assert mover.report["skipped_files"] == [
        {"source": str(f2), "reason": f"duplicate of {f1}"}
    ]


def test_undo_move_mode_restores_files_and_recreates_parent_dirs(tmp_path):
    src = tmp_path / "source" / "nested" / "notes.txt"
    src.parent.mkdir(parents=True)
    src.write_text("important", encoding="utf-8")
    out_dir = tmp_path / "organized"

    mover = Mover(str(out_dir), use_symlinks=False)
    mover.move_file(src, "Documents", dry_run=False)
    mover.save_report(dry_run=False)

    # Delete original parent folder to verify undo recreates it
    src.parent.rmdir()
    assert not src.parent.exists()

    # Dry-run undo first: nothing should change
    dry_summary = Mover.undo(out_dir, dry_run=True)
    assert dry_summary["dry_run"] is True
    assert len(dry_summary["restored"]) == 1
    assert dry_summary["removed"] == []
    assert dry_summary["skipped"] == []
    assert not src.exists()
    assert (out_dir / "Documents" / "notes.txt").exists()

    # Real undo
    summary = Mover.undo(out_dir / "cleaning_report.json", dry_run=False)
    assert len(summary["restored"]) == 1
    assert summary["removed"] == []
    assert summary["skipped"] == []
    assert src.read_text(encoding="utf-8") == "important"
    assert not (out_dir / "Documents" / "notes.txt").exists()


def test_undo_move_skips_when_source_already_exists_or_dest_missing(tmp_path):
    src1 = tmp_path / "src" / "conflict.txt"
    src2 = tmp_path / "src" / "gone.txt"
    src1.parent.mkdir()
    src1.write_text("original", encoding="utf-8")
    src2.write_text("missing later", encoding="utf-8")
    out_dir = tmp_path / "organized"

    mover = Mover(str(out_dir), use_symlinks=False)
    mover.move_file(src1, "Documents", dry_run=False)
    mover.move_file(src2, "Documents", dry_run=False)
    mover.save_report(dry_run=False)

    # Create a new file at src1 to trigger conflict protection
    src1.write_text("new file do not overwrite", encoding="utf-8")
    # Remove moved dest for src2
    (out_dir / "Documents" / "gone.txt").unlink()

    summary = Mover.undo(out_dir, dry_run=False)
    assert summary["restored"] == []
    assert summary["removed"] == []
    assert len(summary["skipped"]) == 2
    reasons = {item["source"]: item["reason"] for item in summary["skipped"]}
    assert "already exists" in reasons[str(src1)]
    assert "does not exist" in reasons[str(src2)]
    # Neither file was overwritten or lost
    assert src1.read_text(encoding="utf-8") == "new file do not overwrite"
    assert (out_dir / "Documents" / "conflict.txt").read_text(encoding="utf-8") == "original"


def test_undo_symlink_mode_unlinks_verified_symlink_and_supports_dry_run(tmp_path):
    src = tmp_path / "source.txt"
    src.write_text("real data", encoding="utf-8")
    out_dir = tmp_path / "organized"

    mover = Mover(str(out_dir), use_symlinks=True)
    try:
        mover.move_file(src, "Documents", dry_run=False)
    except OSError:
        pytest.skip("OS does not permit symlink creation")
    if mover.report["skipped_files"]:
        pytest.skip(f"OS does not permit symlink creation: {mover.report['skipped_files']}")
    mover.save_report(dry_run=False)

    dest = out_dir / "Documents" / "source.txt"
    assert dest.is_symlink()

    dry_summary = Mover.undo(out_dir, dry_run=True)
    assert len(dry_summary["removed"]) == 1
    assert dest.is_symlink()  # Still present after dry-run

    summary = Mover.undo(out_dir, dry_run=False)
    assert len(summary["removed"]) == 1
    assert summary["restored"] == []
    assert summary["skipped"] == []
    assert not dest.exists() and not dest.is_symlink()
    assert src.read_text(encoding="utf-8") == "real data"


def test_undo_symlink_refuses_regular_file_and_unrelated_symlink(tmp_path):
    src_real = tmp_path / "src_real.txt"
    src_other = tmp_path / "src_other.txt"
    unrelated_target = tmp_path / "unrelated.txt"
    src_real.write_text("a", encoding="utf-8")
    src_other.write_text("b", encoding="utf-8")
    unrelated_target.write_text("c", encoding="utf-8")

    out_dir = tmp_path / "organized"
    cat_dir = out_dir / "Documents"
    cat_dir.mkdir(parents=True)

    # Regular file at dest where report says SYMLINK
    regular_dest = cat_dir / "src_real.txt"
    regular_dest.write_text("precious regular file", encoding="utf-8")

    # Symlink pointing to an UNRELATED target
    unrelated_link = cat_dir / "src_other.txt"
    try:
        os.symlink(unrelated_target.resolve(), unrelated_link)
    except OSError:
        pytest.skip("OS does not permit symlink creation")

    # Missing destination
    missing_dest = cat_dir / "missing.txt"

    report = {
        "mode": "symlink",
        "summary": {"Documents": 3},
        "skipped_files": [],
        "moved_files": [
            {"source": str(src_real), "destination": str(regular_dest), "category": "Documents"},
            {"source": str(src_other), "destination": str(unrelated_link), "category": "Documents"},
            {"source": str(tmp_path / "missing.txt"), "destination": str(missing_dest), "category": "Documents"},
        ],
    }
    report_file = out_dir / "cleaning_report.json"
    report_file.write_text(json.dumps(report), encoding="utf-8")

    summary = Mover.undo(report_file, dry_run=False)
    assert summary["removed"] == []
    assert summary["restored"] == []
    assert len(summary["skipped"]) == 3

    reasons = {item["destination"]: item["reason"] for item in summary["skipped"]}
    assert "not a symlink" in reasons[str(regular_dest)]
    assert "does not match source" in reasons[str(unrelated_link)]
    assert "does not exist" in reasons[str(missing_dest)]

    # Neither regular file nor unrelated symlink was touched
    assert regular_dest.read_text(encoding="utf-8") == "precious regular file"
    assert unrelated_link.is_symlink()


def test_undo_legacy_report_without_mode_field(tmp_path):
    src = tmp_path / "legacy_src.txt"
    out_dir = tmp_path / "organized"
    dest = out_dir / "Documents" / "legacy_src.txt"
    dest.parent.mkdir(parents=True)
    dest.write_text("moved earlier", encoding="utf-8")

    legacy_report = {
        "summary": {"Documents": 1},
        "skipped_files": [],
        "moved_files": [
            {"source": str(src), "destination": str(dest), "category": "Documents"}
        ],
    }
    (out_dir / "cleaning_report.json").write_text(json.dumps(legacy_report), encoding="utf-8")

    summary = Mover.undo(out_dir, dry_run=False)
    assert len(summary["restored"]) == 1
    assert src.read_text(encoding="utf-8") == "moved earlier"
    assert not dest.exists()


def test_undo_missing_or_invalid_report_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        Mover.undo(tmp_path / "does_not_exist")

    bad_report = tmp_path / "bad.json"
    bad_report.write_text(json.dumps({"not_moved_files": True}), encoding="utf-8")
    with pytest.raises(ValueError):
        Mover.undo(bad_report)


def test_undo_move_skips_directory_at_destination(tmp_path):
    src = tmp_path / "src" / "folder_target"
    out_dir = tmp_path / "organized"
    dest_dir = out_dir / "Documents" / "folder_target"
    dest_dir.mkdir(parents=True)
    inner = dest_dir / "keep.txt"
    inner.write_text("do not move dir", encoding="utf-8")

    report = {
        "mode": "move",
        "summary": {"Documents": 1},
        "skipped_files": [],
        "moved_files": [
            {"source": str(src), "destination": str(dest_dir), "category": "Documents", "mode": "move"}
        ],
    }
    (out_dir / "cleaning_report.json").write_text(json.dumps(report), encoding="utf-8")

    summary = Mover.undo(out_dir, dry_run=False)
    assert summary["restored"] == []
    assert summary["removed"] == []
    assert len(summary["skipped"]) == 1
    assert summary["skipped"][0]["reason"] == "destination is not a regular file"
    assert dest_dir.is_dir()
    assert inner.read_text(encoding="utf-8") == "do not move dir"
    assert not src.exists()


def test_undo_move_refuses_valid_and_broken_symlinks_at_destination(tmp_path):
    out_dir = tmp_path / "organized"
    cat_dir = out_dir / "Documents"
    cat_dir.mkdir(parents=True)

    real_target = tmp_path / "real_target.txt"
    real_target.write_text("real", encoding="utf-8")

    valid_link = cat_dir / "valid_link.txt"
    broken_link = cat_dir / "broken_link.txt"
    missing_target = tmp_path / "never_existed.txt"

    try:
        os.symlink(real_target.resolve(), valid_link)
        os.symlink(missing_target.resolve(), broken_link)
    except OSError:
        pytest.skip("OS does not permit symlink creation")

    src_valid = tmp_path / "src" / "valid_link.txt"
    src_broken = tmp_path / "src" / "broken_link.txt"
    report = {
        "mode": "move",
        "summary": {"Documents": 2},
        "skipped_files": [],
        "moved_files": [
            {"source": str(src_valid), "destination": str(valid_link), "category": "Documents", "mode": "move"},
            {"source": str(src_broken), "destination": str(broken_link), "category": "Documents", "mode": "move"},
        ],
    }
    (out_dir / "cleaning_report.json").write_text(json.dumps(report), encoding="utf-8")

    summary = Mover.undo(out_dir, dry_run=False)
    assert summary["restored"] == []
    assert summary["removed"] == []
    assert len(summary["skipped"]) == 2
    reasons = {item["destination"]: item["reason"] for item in summary["skipped"]}
    assert reasons[str(valid_link)] == "destination is a symlink, refusing to move"
    assert reasons[str(broken_link)] == "destination is a symlink, refusing to move"
    assert valid_link.is_symlink()
    assert broken_link.is_symlink()
    assert not src_valid.exists() and not src_valid.is_symlink()
    assert not src_broken.exists() and not src_broken.is_symlink()


def test_undo_skips_malformed_source_and_destination_entries(tmp_path):
    out_dir = tmp_path / "organized"
    out_dir.mkdir()
    valid_src = tmp_path / "valid_src.txt"
    valid_dest = out_dir / "Documents" / "valid_src.txt"
    valid_dest.parent.mkdir(parents=True)
    valid_dest.write_text("valid payload", encoding="utf-8")

    report = {
        "mode": "move",
        "summary": {"Documents": 1},
        "skipped_files": [],
        "moved_files": [
            "not-a-dict",
            {"source": None, "destination": str(valid_dest)},
            {"source": str(valid_src), "destination": None},
            {"source": 123, "destination": str(valid_dest)},
            {"source": str(valid_src), "destination": ["a", "b"]},
            {"source": "", "destination": str(valid_dest)},
            {"source": "   ", "destination": str(valid_dest)},
            {"source": str(valid_src), "destination": ""},
            {"source": str(valid_src), "destination": "   "},
            {"source": str(valid_src), "destination": str(valid_dest), "mode": "move"},
        ],
    }
    (out_dir / "cleaning_report.json").write_text(json.dumps(report), encoding="utf-8")

    summary = Mover.undo(out_dir, dry_run=False)
    assert len(summary["restored"]) == 1
    assert valid_src.read_text(encoding="utf-8") == "valid payload"
    assert len(summary["skipped"]) == 9
    assert all(item["reason"] == "malformed report entry" for item in summary["skipped"])


def test_undo_legacy_report_skips_ambiguous_transaction_log_entry(tmp_path):
    src = tmp_path / "ambiguous_src.txt"
    out_dir = tmp_path / "organized"
    dest = out_dir / "Documents" / "ambiguous_src.txt"
    dest.parent.mkdir(parents=True)
    dest.write_text("do not guess", encoding="utf-8")

    # Transaction log records both SYMLINK and MOVE for the same destination
    log_lines = [
        f"[2026-01-01T00:00:00] SYMLINK: {src} -> {dest}\n",
        f"[2026-01-01T00:01:00] MOVE: {src} -> {dest}\n",
    ]
    (out_dir / "transaction.log").write_text("".join(log_lines), encoding="utf-8")

    legacy_report = {
        "summary": {"Documents": 1},
        "skipped_files": [],
        "moved_files": [
            {"source": str(src), "destination": str(dest), "category": "Documents"}
        ],
    }
    (out_dir / "cleaning_report.json").write_text(json.dumps(legacy_report), encoding="utf-8")

    summary = Mover.undo(out_dir, dry_run=False)
    assert summary["restored"] == []
    assert summary["removed"] == []
    assert len(summary["skipped"]) == 1
    assert summary["skipped"][0]["reason"] == "ambiguous legacy report entry"
    assert dest.read_text(encoding="utf-8") == "do not guess"
    assert not src.exists()


def test_move_file_persists_report_incrementally_without_save_report(tmp_path):
    src = tmp_path / "src" / "important.txt"
    src.parent.mkdir()
    src.write_text("persisted immediately", encoding="utf-8")
    out_dir = tmp_path / "organized"

    mover = Mover(str(out_dir), use_symlinks=False)
    mover.move_file(src, "Documents", dry_run=False)

    # Simulate an abrupt interruption before mover.save_report() is called
    assert mover.report_file.exists()
    persisted = json.loads(mover.report_file.read_text(encoding="utf-8"))
    assert len(persisted["moved_files"]) == 1
    assert persisted["summary"] == {"Documents": 1}

    summary = Mover.undo(out_dir, dry_run=False)
    assert len(summary["restored"]) == 1
    assert src.read_text(encoding="utf-8") == "persisted immediately"


def test_save_report_is_atomic_and_preserves_existing_report_on_failure(tmp_path):
    out_dir = tmp_path / "organized"
    out_dir.mkdir()
    existing_payload = {
        "mode": "move",
        "summary": {"Documents": 1},
        "skipped_files": [],
        "moved_files": [{"source": "a", "destination": "b", "category": "Documents", "mode": "move"}],
    }
    report_file = out_dir / "cleaning_report.json"
    report_file.write_text(json.dumps(existing_payload), encoding="utf-8")

    mover = Mover(str(out_dir), use_symlinks=False)
    mover.report["summary"]["Images"] = 1
    mover.report["moved_files"].append({
        "source": "c", "destination": "d", "category": "Images", "mode": "move"
    })

    with patch("mover.os.replace", side_effect=OSError("simulated crash during replace")):
        with pytest.raises(OSError):
            mover.save_report(dry_run=False)

    # Original report remains intact and temp files were cleaned up
    assert json.loads(report_file.read_text(encoding="utf-8")) == existing_payload
    assert [p.name for p in out_dir.iterdir()] == ["cleaning_report.json"]


def test_subsequent_run_merges_with_prior_report_and_preserves_undo(tmp_path):
    src1 = tmp_path / "src1" / "first.txt"
    src2 = tmp_path / "src2" / "second.png"
    src1.parent.mkdir()
    src2.parent.mkdir()
    src1.write_text("one", encoding="utf-8")
    src2.write_bytes(b"PNG")
    out_dir = tmp_path / "organized"

    mover1 = Mover(str(out_dir), use_symlinks=False)
    mover1.move_file(src1, "Documents", dry_run=False)

    # Second run into the same output directory
    mover2 = Mover(str(out_dir), use_symlinks=False)
    mover2.move_file(src2, "Images", dry_run=False)

    merged = json.loads((out_dir / "cleaning_report.json").read_text(encoding="utf-8"))
    assert merged["summary"] == {"Documents": 1, "Images": 1}
    assert len(merged["moved_files"]) == 2

    # Dry-run on a third run must not touch the merged report
    src3 = tmp_path / "src2" / "third.txt"
    src3.write_text("three", encoding="utf-8")
    mover3 = Mover(str(out_dir), use_symlinks=False)
    mover3.move_file(src3, "Documents", dry_run=True)
    assert len(json.loads((out_dir / "cleaning_report.json").read_text(encoding="utf-8"))["moved_files"]) == 2

    # Full undo rolls back both prior and subsequent runs
    summary = Mover.undo(out_dir, dry_run=False)
    assert len(summary["restored"]) == 2
    assert src1.read_text(encoding="utf-8") == "one"
    assert src2.read_bytes() == b"PNG"
