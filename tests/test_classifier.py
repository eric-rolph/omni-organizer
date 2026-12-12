import pytest
import yaml
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from classifier import (
    Classifier,
    DEFAULT_LLM_API_KEY,
    DEFAULT_LLM_BASE_URL,
    DEFAULT_LLM_MODEL,
)


def _mock_openai_response(content):
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=content))]
    )


def _write_custom_config(tmp_path, llm=None, categories=None):
    cfg_data = {
        "blacklists": {"windows": [], "mac": [], "linux": []},
        "ignore_dirs": [],
        "categories": categories if categories is not None else {
            "Documents": [".pdf", ".txt"],
            "Images": [".png", ".jpg"],
            "Code": [".py"],
        },
    }
    if llm is not None:
        cfg_data["llm"] = llm
    cfg_path = tmp_path / "custom_config.yaml"
    cfg_path.write_text(yaml.safe_dump(cfg_data), encoding="utf-8")
    return cfg_path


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


def test_llm_classification_canonical_case_insensitive_match(tmp_path):
    unknown = tmp_path / "mystery.xyz123"
    unknown.write_text("data", encoding="utf-8")

    mock_client = MagicMock()
    mock_client.chat.completions.create.side_effect = [
        _mock_openai_response("  `documents`  "),
        _mock_openai_response("IMAGES"),
        _mock_openai_response('"code."'),
        _mock_openai_response("misc"),
    ]

    with patch("classifier.OpenAI", return_value=mock_client):
        clf = Classifier(use_llm=True, deep_scan=False)
        with patch("classifier.mimetypes.guess_type", return_value=(None, None)):
            assert clf.classify(unknown) == "Documents"
            assert clf.classify(unknown) == "Images"
            assert clf.classify(unknown) == "Code"
            assert clf.classify(unknown) == "Misc"

    assert mock_client.chat.completions.create.call_count == 4


def test_llm_strict_validation_rejects_hallucinated_and_path_traversal(tmp_path):
    unknown = tmp_path / "mystery.xyz123"
    unknown.write_text("data", encoding="utf-8")

    bad_outputs = [
        "2026_Taxes",
        "Receipts",
        "../Documents",
        "..\\Images",
        "../../etc/passwd",
        "Documents/../Secret",
        "Documents/Subfolder",
        "  `2026_Taxes` /../!  ",
        "Documents\nExtra explanation",
        "!!!@@@###",
    ]

    mock_client = MagicMock()
    mock_client.chat.completions.create.side_effect = [
        _mock_openai_response(out) for out in bad_outputs
    ]

    with patch("classifier.OpenAI", return_value=mock_client):
        clf = Classifier(use_llm=True, deep_scan=False)
        with patch("classifier.mimetypes.guess_type", return_value=(None, None)):
            for _ in bad_outputs:
                assert clf.classify(unknown) == "Misc"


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
        _mock_openai_response("documents"),
        _mock_openai_response("IMAGES"),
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
            assert clf.classify(doc) == "Documents"
            assert clf.classify(pic) == "Images"

    first_call_msgs = mock_client.chat.completions.create.call_args_list[0].kwargs["messages"]
    assert "Invoice #1042" in first_call_msgs[1]["content"]

    second_call_msgs = mock_client.chat.completions.create.call_args_list[1].kwargs["messages"]
    assert second_call_msgs[1]["content"][1]["image_url"]["url"].startswith("data:image/jpeg;base64,")


def test_classifier_init_disables_llm_when_client_fails():
    with patch("classifier.OpenAI", side_effect=RuntimeError("no server")):
        clf = Classifier(use_llm=True, deep_scan=True)

    assert clf.use_llm is False
    assert clf.deep_scan is False


def test_llm_config_precedence_defaults_config_env_cli(tmp_path, monkeypatch):
    monkeypatch.delenv("OMNI_LLM_BASE_URL", raising=False)
    monkeypatch.delenv("OMNI_LLM_MODEL", raising=False)
    monkeypatch.delenv("OMNI_LLM_API_KEY", raising=False)

    # 1. Defaults when llm section is omitted from config
    cfg_no_llm = _write_custom_config(tmp_path, llm=None)
    with patch("classifier.OpenAI") as mock_openai:
        clf = Classifier(config_path=str(cfg_no_llm), use_llm=True)
    assert clf.base_url == DEFAULT_LLM_BASE_URL
    assert clf.model == DEFAULT_LLM_MODEL
    assert clf.api_key == DEFAULT_LLM_API_KEY
    mock_openai.assert_called_once_with(base_url=DEFAULT_LLM_BASE_URL, api_key=DEFAULT_LLM_API_KEY)

    # 2. config.yaml overrides defaults
    cfg_with_llm = _write_custom_config(
        tmp_path,
        llm={
            "base_url": "http://config-host:8000/v1",
            "model": "config-model",
            "api_key": "config-key",
        },
    )
    with patch("classifier.OpenAI") as mock_openai:
        clf = Classifier(config_path=str(cfg_with_llm), use_llm=True)
    assert clf.base_url == "http://config-host:8000/v1"
    assert clf.model == "config-model"
    assert clf.api_key == "config-key"
    mock_openai.assert_called_once_with(
        base_url="http://config-host:8000/v1", api_key="config-key"
    )

    # 3. Env vars override config.yaml
    monkeypatch.setenv("OMNI_LLM_BASE_URL", "http://env-host:9000/v1")
    monkeypatch.setenv("OMNI_LLM_MODEL", "env-model")
    monkeypatch.setenv("OMNI_LLM_API_KEY", "env-key")
    with patch("classifier.OpenAI") as mock_openai:
        clf = Classifier(config_path=str(cfg_with_llm), use_llm=True)
    assert clf.base_url == "http://env-host:9000/v1"
    assert clf.model == "env-model"
    assert clf.api_key == "env-key"
    mock_openai.assert_called_once_with(
        base_url="http://env-host:9000/v1", api_key="env-key"
    )

    # 4. CLI / explicit args override env vars & config.yaml and are used during completion call
    unknown = tmp_path / "mystery.xyz123"
    unknown.write_text("data", encoding="utf-8")
    mock_client = MagicMock()
    mock_client.chat.completions.create.return_value = _mock_openai_response("Documents")

    with patch("classifier.OpenAI", return_value=mock_client) as mock_openai:
        clf = Classifier(
            config_path=str(cfg_with_llm),
            use_llm=True,
            base_url="http://cli-host:11434/v1",
            model="cli-model",
            api_key="cli-key",
        )
        with patch("classifier.mimetypes.guess_type", return_value=(None, None)):
            assert clf.classify(unknown) == "Documents"

    assert clf.base_url == "http://cli-host:11434/v1"
    assert clf.model == "cli-model"
    assert clf.api_key == "cli-key"
    mock_openai.assert_called_once_with(
        base_url="http://cli-host:11434/v1", api_key="cli-key"
    )
    assert mock_client.chat.completions.create.call_args.kwargs["model"] == "cli-model"


def test_classifier_handles_null_and_non_dict_llm_and_none_extensions(tmp_path, monkeypatch):
    monkeypatch.delenv("OMNI_LLM_BASE_URL", raising=False)
    monkeypatch.delenv("OMNI_LLM_MODEL", raising=False)
    monkeypatch.delenv("OMNI_LLM_API_KEY", raising=False)

    # llm: null and category with None extensions (LLM-only category)
    cfg_null_llm = tmp_path / "null_llm.yaml"
    cfg_null_llm.write_text(
        "llm: null\ncategories:\n  Documents:\n    - .pdf\n  Receipts: null\n",
        encoding="utf-8",
    )
    clf = Classifier(config_path=str(cfg_null_llm), use_llm=False)
    assert clf.base_url == DEFAULT_LLM_BASE_URL
    assert clf.model == DEFAULT_LLM_MODEL
    assert clf.api_key == DEFAULT_LLM_API_KEY
    assert clf.ext_to_cat == {".pdf": "Documents"}
    assert "Receipts" in clf.allowed_categories
    assert clf._validate_category("receipts") == "Receipts"

    # Non-dict llm: and non-dict categories:
    cfg_bad_sections = tmp_path / "bad_sections.yaml"
    cfg_bad_sections.write_text(
        yaml.safe_dump({"llm": "not-a-dict", "categories": ["Documents"]}),
        encoding="utf-8",
    )
    clf2 = Classifier(config_path=str(cfg_bad_sections), use_llm=False)
    assert clf2.base_url == DEFAULT_LLM_BASE_URL
    assert clf2.categories == {}
    assert clf2.allowed_categories == {"Misc"}


def test_classifier_rejects_non_dict_yaml_root(tmp_path):
    bad_root = tmp_path / "bad_root.yaml"
    bad_root.write_text("- item1\n- item2\n", encoding="utf-8")
    with pytest.raises(ValueError):
        Classifier(config_path=str(bad_root), use_llm=False)


def test_prompts_yaml_aligns_with_strict_allowed_categories():
    prompts_path = Path(__file__).resolve().parent.parent / "prompts.yaml"
    data = yaml.safe_load(prompts_path.read_text(encoding="utf-8"))
    strategies = data["strategies"]

    sys_prompt = strategies["default"]["system_prompt"]
    img_prompt = strategies["image_default"]["prompt"]
    txt_prompt = strategies["text_default"]["prompt"]

    assert "Allowed categories" in sys_prompt
    assert "Allowed categories" in img_prompt
    assert "Allowed categories" in txt_prompt
    assert "Python_Projects" not in sys_prompt
    assert "2023_Taxes" not in sys_prompt
