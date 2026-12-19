import json
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
import yaml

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
    assert report["mode"] == "move"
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


def test_cli_undo_restores_moved_files_and_supports_dry_run(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    doc = src / "report.pdf"
    doc.write_bytes(b"%PDF-content")
    out = tmp_path / "dest"

    with patch.object(cli.Scanner, "scan", return_value=iter([doc])):
        cli.main([str(src), str(out), "--move"])

    assert not doc.exists()
    assert (out / "Documents" / "report.pdf").exists()

    # Dry-run undo leaves moved file in destination
    cli.main(["--undo", str(out), "--dry-run"])
    assert not doc.exists()
    assert (out / "Documents" / "report.pdf").exists()

    # Real undo restores file back to source
    cli.main(["--undo", str(out)])
    assert doc.read_bytes() == b"%PDF-content"
    assert not (out / "Documents" / "report.pdf").exists()


def test_cli_undo_missing_report_exits_with_error(tmp_path):
    with pytest.raises(SystemExit) as exc:
        cli.main(["--undo", str(tmp_path / "missing_dir")])
    assert exc.value.code == 1


def test_cli_skip_duplicates_skips_identical_content(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    first = src / "a.txt"
    dup = src / "b.txt"
    other = src / "c.txt"
    first.write_text("same payload", encoding="utf-8")
    dup.write_text("same payload", encoding="utf-8")
    other.write_text("unique payload", encoding="utf-8")
    out = tmp_path / "dest"

    with patch.object(cli.Scanner, "scan", return_value=iter([first, dup, other])):
        with patch.object(cli.Classifier, "classify", wraps=cli.Classifier().classify) as spy_classify:
            cli.main([str(src), str(out), "--move", "--skip-duplicates"])

    assert spy_classify.call_count == 2  # Duplicate skipped before classification
    assert (out / "Documents" / "a.txt").exists()
    assert not (out / "Documents" / "b.txt").exists()
    assert dup.exists()
    assert (out / "Documents" / "c.txt").exists()

    report = json.loads((out / "cleaning_report.json").read_text(encoding="utf-8"))
    assert report["summary"] == {"Documents": 2}
    assert report["skipped_files"] == [
        {"source": str(dup), "reason": f"duplicate of {first}"}
    ]


def test_cli_passes_config_base_url_and_model_overrides(tmp_path, monkeypatch):
    monkeypatch.setenv("OMNI_LLM_BASE_URL", "http://env:1234/v1")
    monkeypatch.setenv("OMNI_LLM_MODEL", "env-model")
    monkeypatch.setenv("OMNI_LLM_API_KEY", "env-secret")

    cfg_path = tmp_path / "custom.yaml"
    cfg_path.write_text(
        yaml.safe_dump({
            "llm": {
                "base_url": "http://cfg:1234/v1",
                "model": "cfg-model",
                "api_key": "cfg-secret",
            },
            "blacklists": {"windows": [], "mac": [], "linux": []},
            "ignore_dirs": [],
            "categories": {"CustomDocs": [".mydoc"]},
        }),
        encoding="utf-8",
    )

    src = tmp_path / "src"
    src.mkdir()
    mystery = src / "unknown.xyz999"
    mystery.write_text("content", encoding="utf-8")
    out = tmp_path / "dest"

    mock_client = MagicMock()
    mock_client.chat.completions.create.return_value = SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content="customdocs"))]
    )

    with patch("classifier.OpenAI", return_value=mock_client) as mock_openai:
        with patch("classifier.mimetypes.guess_type", return_value=(None, None)):
            with patch.object(cli.Scanner, "scan", return_value=iter([mystery])):
                cli.main([
                    str(src),
                    str(out),
                    "--move",
                    "--use-llm",
                    "--config", str(cfg_path),
                    "--base-url", "http://cli-override:9999/v1",
                    "--model", "cli-override-model",
                ])

    mock_openai.assert_called_once_with(
        base_url="http://cli-override:9999/v1",
        api_key="env-secret",
    )
    assert mock_client.chat.completions.create.call_args.kwargs["model"] == "cli-override-model"
    assert (out / "CustomDocs" / "unknown.xyz999").exists()


def test_cli_requires_source_and_destination_without_undo(tmp_path):
    with pytest.raises(SystemExit) as exc:
        cli.main([])
    assert exc.value.code == 2

    with pytest.raises(SystemExit) as exc:
        cli.main([str(tmp_path)])
    assert exc.value.code == 2


@pytest.mark.parametrize("bad_undo", ["", "   "])
def test_cli_rejects_empty_or_whitespace_undo(bad_undo):
    with pytest.raises(SystemExit) as exc:
        cli.main(["--undo", bad_undo])
    assert exc.value.code == 2


@pytest.mark.parametrize(
    "extra_args",
    [
        ["src_dir"],
        ["src_dir", "dest_dir"],
        ["--move"],
        ["--use-llm"],
        ["--deep-scan"],
        ["--skip-duplicates"],
        ["--base-url", "http://localhost:1234/v1"],
        ["--model", "custom-model"],
        ["--config", "custom.yaml"],
    ],
)
def test_cli_rejects_undo_combined_with_conflicting_args(tmp_path, extra_args):
    with pytest.raises(SystemExit) as exc:
        cli.main(["--undo", str(tmp_path), *extra_args])
    assert exc.value.code == 2


def test_cli_undo_handles_oserror_cleanly(tmp_path):
    with patch.object(cli.Mover, "undo", side_effect=PermissionError("access denied")):
        with pytest.raises(SystemExit) as exc:
            cli.main(["--undo", str(tmp_path)])
    assert exc.value.code == 1


def test_cli_accepts_minimal_custom_config_without_blacklists(tmp_path):
    cfg_path = tmp_path / "minimal.yaml"
    cfg_path.write_text(
        yaml.safe_dump({"categories": {"Notes": [".note"]}}),
        encoding="utf-8",
    )
    src = tmp_path / "src"
    src.mkdir()
    note = src / "todo.note"
    note.write_text("buy milk", encoding="utf-8")
    out = tmp_path / "dest"

    cli.main([str(src), str(out), "--move", "--config", str(cfg_path)])

    assert (out / "Notes" / "todo.note").read_text(encoding="utf-8") == "buy milk"


def test_cli_interrupted_move_run_can_still_be_undone(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    first = src / "first.pdf"
    second = src / "second.pdf"
    first.write_bytes(b"%PDF-1")
    second.write_bytes(b"%PDF-2")
    out = tmp_path / "dest"

    original_classify = cli.Classifier.classify

    def fail_on_second(self, path):
        if path.name == "second.pdf":
            raise RuntimeError("simulated crash mid-run")
        return original_classify(self, path)

    with patch.object(cli.Scanner, "scan", return_value=iter([first, second])):
        with patch.object(cli.Classifier, "classify", fail_on_second):
            with pytest.raises(RuntimeError, match="simulated crash"):
                cli.main([str(src), str(out), "--move"])

    assert not first.exists()
    assert (out / "Documents" / "first.pdf").exists()
    assert (out / "cleaning_report.json").exists()

    cli.main(["--undo", str(out)])
    assert first.read_bytes() == b"%PDF-1"
    assert not (out / "Documents" / "first.pdf").exists()


def test_cli_subsequent_move_run_merges_prior_report_for_undo(tmp_path):
    src1 = tmp_path / "src1"
    src2 = tmp_path / "src2"
    src1.mkdir()
    src2.mkdir()
    f1 = src1 / "doc1.pdf"
    f2 = src2 / "photo.png"
    f1.write_bytes(b"%PDF-1")
    f2.write_bytes(b"PNG-2")
    out = tmp_path / "dest"

    with patch.object(cli.Scanner, "scan", return_value=iter([f1])):
        cli.main([str(src1), str(out), "--move"])

    with patch.object(cli.Scanner, "scan", return_value=iter([f2])):
        cli.main([str(src2), str(out), "--move"])

    report = json.loads((out / "cleaning_report.json").read_text(encoding="utf-8"))
    assert report["summary"] == {"Documents": 1, "Images": 1}
    assert len(report["moved_files"]) == 2

    cli.main(["--undo", str(out)])
    assert f1.read_bytes() == b"%PDF-1"
    assert f2.read_bytes() == b"PNG-2"
