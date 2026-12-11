import json
from unittest.mock import patch

import pytest

import cli


def test_cli_exits_with_error_for_missing_source(tmp_path):
    with pytest.raises(SystemExit) as exc:
        cli.main([str(tmp_path / "nonexistent"), str(tmp_path / "out")])
    assert exc.value.code == 1


def test_cli_exits_zero_when_no_files_found(tmp_path):
    src = tmp_path / "empty_src"
    src.mkdir()

    with patch.object(cli.Scanner, "scan", return_value=iter([])):
        with pytest.raises(SystemExit) as exc:
            cli.main([str(src), str(tmp_path / "out"), "--dry-run"])
    assert exc.value.code == 0


def test_cli_end_to_end_move_and_report(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    doc = src / "report.pdf"
    doc.write_bytes(b"%PDF")
    img = src / "photo.png"
    img.write_bytes(b"PNG")
    out = tmp_path / "dest"

    with patch.object(cli.Scanner, "scan", return_value=iter([doc, img])):
        cli.main([str(src), str(out), "--move"])

    assert (out / "Documents" / "report.pdf").exists()
    assert (out / "Images" / "photo.png").exists()
    report = json.loads((out / "cleaning_report.json").read_text(encoding="utf-8"))
    assert report["summary"] == {"Documents": 1, "Images": 1}


def test_cli_dry_run_leaves_source_untouched(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    code = src / "app.py"
    code.write_text("print('hi')", encoding="utf-8")
    out = tmp_path / "dest"

    with patch.object(cli.Scanner, "scan", return_value=iter([code])):
        cli.main([str(src), str(out), "--dry-run"])

    assert code.exists()
    assert not out.exists()
