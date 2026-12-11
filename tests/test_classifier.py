from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from classifier import Classifier


def _mock_openai_response(content):
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=content))]
    )


def test_fast_path_extension_classification(tmp_path):
    clf = Classifier(use_llm=False, deep_scan=False)

    assert clf.classify(tmp_path / "photo.JPG") == "Images"
    assert clf.classify(tmp_path / "script.py") == "Code"
    assert clf.classify(tmp_path / "report.pdf") == "Documents"
    assert clf.classify(tmp_path / "archive.zip") == "Archives"
    assert clf.classify(tmp_path / "video.mp4") == "Media"
    assert clf.classify(tmp_path / "setup.exe") == "Installers"


def test_mimetype_fallback_and_misc_without_llm(tmp_path):
    clf = Classifier(use_llm=False, deep_scan=False)

    with patch("classifier.mimetypes.guess_type", return_value=("text/x-custom", None)):
        assert clf.classify(tmp_path / "readme.customtext") == "Documents"

    with patch("classifier.mimetypes.guess_type", return_value=("image/x-custom", None)):
        assert clf.classify(tmp_path / "scan.customimg") == "Images"

    with patch("classifier.mimetypes.guess_type", return_value=("audio/x-custom", None)):
        assert clf.classify(tmp_path / "clip.customaud") == "Media"

    with patch("classifier.mimetypes.guess_type", return_value=(None, None)):
        assert clf.classify(tmp_path / "mystery.xyz123") == "Misc"


def test_llm_classification_for_unknown_file_sanitizes_output(tmp_path):
    unknown = tmp_path / "mystery.xyz123"
    unknown.write_text("data", encoding="utf-8")

    mock_client = MagicMock()
    mock_client.chat.completions.create.return_value = _mock_openai_response(
        "  `2026_Taxes` /../!  "
    )

    with patch("classifier.OpenAI", return_value=mock_client):
        clf = Classifier(use_llm=True, deep_scan=False)
        with patch("classifier.mimetypes.guess_type", return_value=(None, None)):
            category = clf.classify(unknown)

    assert category == "2026_Taxes"
    mock_client.chat.completions.create.assert_called_once()


def test_llm_handles_empty_response_and_errors(tmp_path):
    unknown = tmp_path / "mystery.xyz123"
    unknown.write_text("data", encoding="utf-8")

    mock_client = MagicMock()
    mock_client.chat.completions.create.return_value = _mock_openai_response("   ")

    with patch("classifier.OpenAI", return_value=mock_client):
        clf = Classifier(use_llm=True, deep_scan=False)
        with patch("classifier.mimetypes.guess_type", return_value=(None, None)):
            assert clf.classify(unknown) == "Misc"

    mock_client.chat.completions.create.side_effect = RuntimeError("connection refused")
    with patch("classifier.OpenAI", return_value=mock_client):
        clf = Classifier(use_llm=True, deep_scan=False)
        with patch("classifier.mimetypes.guess_type", return_value=(None, None)):
            assert clf.classify(unknown) == "Misc"


def test_deep_scan_implies_llm_and_routes_text_and_image_digests(tmp_path):
    doc = tmp_path / "invoice.txt"
    doc.write_text("Invoice #1042 Total: $500", encoding="utf-8")
    pic = tmp_path / "sunset.png"
    pic.write_bytes(b"fake")

    mock_client = MagicMock()
    mock_client.chat.completions.create.side_effect = [
        _mock_openai_response("Receipts"),
        _mock_openai_response("Landscapes"),
    ]

    with patch("classifier.OpenAI", return_value=mock_client):
        clf = Classifier(use_llm=False, deep_scan=True)
        assert clf.use_llm is True

        with patch.object(
            clf.extractor,
            "digest",
            side_effect=[
                {"type": "text", "content": "Invoice #1042"},
                {"type": "image", "content": "ZmFrZQ=="},
            ],
        ):
            assert clf.classify(doc) == "Receipts"
            assert clf.classify(pic) == "Landscapes"

    first_call_msgs = mock_client.chat.completions.create.call_args_list[0].kwargs["messages"]
    assert "Invoice #1042" in first_call_msgs[1]["content"]

    second_call_msgs = mock_client.chat.completions.create.call_args_list[1].kwargs["messages"]
    assert second_call_msgs[1]["content"][1]["image_url"]["url"].startswith("data:image/jpeg;base64,")


def test_classifier_init_disables_llm_when_client_fails():
    with patch("classifier.OpenAI", side_effect=RuntimeError("no server")):
        clf = Classifier(use_llm=True, deep_scan=True)

    assert clf.use_llm is False
    assert clf.deep_scan is False
