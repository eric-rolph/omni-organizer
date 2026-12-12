import os
import yaml
import mimetypes
from pathlib import Path
from openai import OpenAI
from rich.console import Console
from extractor import Extractor

console = Console()
_MODULE_DIR = Path(__file__).resolve().parent

DEFAULT_LLM_BASE_URL = "http://localhost:1234/v1"
DEFAULT_LLM_MODEL = "local-model"
DEFAULT_LLM_API_KEY = "lm-studio"


def _resolve_setting(cli_value: str | None, env_var: str, config_value: str | None, default: str) -> str:
    """Resolve a setting using precedence: CLI flag > env var > config.yaml > default."""
    for candidate in (cli_value, os.environ.get(env_var), config_value, default):
        if candidate is not None and str(candidate).strip():
            return str(candidate).strip()
    return default


class Classifier:
    def __init__(
        self,
        config_path: str = "config.yaml",
        use_llm: bool = False,
        deep_scan: bool = False,
        prompts_path: str = "prompts.yaml",
        base_url: str | None = None,
        model: str | None = None,
        api_key: str | None = None,
    ):
        cfg = Path(config_path)
        if not cfg.exists() and config_path == "config.yaml" and (_MODULE_DIR / "config.yaml").exists():
            cfg = _MODULE_DIR / "config.yaml"
        with open(cfg, "r", encoding="utf-8") as f:
            loaded_cfg = yaml.safe_load(f)
        if loaded_cfg is None:
            self.config = {}
        elif isinstance(loaded_cfg, dict):
            self.config = loaded_cfg
        else:
            raise ValueError(f"Config file '{cfg}' must contain a YAML mapping")

        prompts = Path(prompts_path)
        if not prompts.exists() and prompts_path == "prompts.yaml":
            if (cfg.resolve().parent / "prompts.yaml").exists():
                prompts = cfg.resolve().parent / "prompts.yaml"
            elif (_MODULE_DIR / "prompts.yaml").exists():
                prompts = _MODULE_DIR / "prompts.yaml"
        with open(prompts, "r", encoding="utf-8") as f:
            loaded_prompts = yaml.safe_load(f)
        if loaded_prompts is None:
            self.prompts = {}
        elif isinstance(loaded_prompts, dict):
            self.prompts = loaded_prompts
        else:
            raise ValueError(f"Prompts file '{prompts}' must contain a YAML mapping")

        self.use_llm = use_llm
        self.deep_scan = deep_scan
        if self.deep_scan:
            self.use_llm = True  # Deep scan requires LLM
            self.extractor = Extractor()

        raw_categories = self.config.get("categories")
        self.categories = raw_categories if isinstance(raw_categories, dict) else {}
        self.allowed_categories = set(self.categories.keys()) | {"Misc"}
        self._category_lookup = {str(cat).lower(): str(cat) for cat in self.categories}
        self._category_lookup.setdefault("misc", "Misc")

        self.ext_to_cat = {}
        for cat, exts in self.categories.items():
            if not isinstance(exts, (list, tuple, set)):
                continue
            for ext in (exts or []):
                if isinstance(ext, str) and ext.strip():
                    self.ext_to_cat[ext.strip().lower()] = str(cat)

        raw_llm = self.config.get("llm")
        llm_cfg = raw_llm if isinstance(raw_llm, dict) else {}
        self.base_url = _resolve_setting(
            base_url, "OMNI_LLM_BASE_URL", llm_cfg.get("base_url"), DEFAULT_LLM_BASE_URL
        )
        self.model = _resolve_setting(
            model, "OMNI_LLM_MODEL", llm_cfg.get("model"), DEFAULT_LLM_MODEL
        )
        self.api_key = _resolve_setting(
            api_key, "OMNI_LLM_API_KEY", llm_cfg.get("api_key"), DEFAULT_LLM_API_KEY
        )

        if self.use_llm:
            try:
                # Use configured OpenAI-compatible endpoint (e.g. LM Studio, Ollama, OpenAI)
                self.client = OpenAI(base_url=self.base_url, api_key=self.api_key)
            except Exception as e:
                console.print(f"[red]Failed to initialize LLM client: {e}[/red]")
                self.use_llm = False
                self.deep_scan = False

    def _validate_category(self, raw_category: str | None) -> str:
        """Strictly validate an LLM category against allowed categories.

        Supports case-insensitive matching to canonical category names and
        falls back to 'Misc' on unknown categories, garbage, or path-traversal
        attempts.
        """
        if not raw_category:
            return "Misc"
        raw = str(raw_category).strip()
        if not raw:
            return "Misc"
        if any(token in raw for token in ("/", "\\", "..", "\x00")):
            return "Misc"
        cleaned = raw.strip(" \t\r\n`'\"*.:;!?()[]{}")
        if not cleaned:
            return "Misc"
        return self._category_lookup.get(cleaned.lower(), "Misc")

    def classify(self, file_path: Path) -> str:
        """Categorize a file into a logical bucket."""
        ext = file_path.suffix.lower()

        # Fast path bypass if not deep scanning
        if not self.deep_scan:
            if ext in self.ext_to_cat:
                return self.ext_to_cat[ext]

            mime_type, _ = mimetypes.guess_type(str(file_path))
            if mime_type:
                if mime_type.startswith('image/'): return 'Images'
                if mime_type.startswith('video/') or mime_type.startswith('audio/'): return 'Media'
                if mime_type.startswith('text/'): return 'Documents'

        # Agentic path
        if self.use_llm:
            return self._ask_llm(file_path)

        return 'Misc'

    def _ask_llm(self, file_path: Path) -> str:
        """Use LLM to intelligently categorize unknown files or deep scan them."""
        filename = file_path.name
        valid_cats = list(self.categories.keys()) + (
            ["Misc"] if "Misc" not in self.categories else []
        )

        system_prompt = self.prompts['strategies']['default']['system_prompt']
        messages = [{"role": "system", "content": system_prompt}]

        if self.deep_scan:
            digest = self.extractor.digest(file_path)

            if digest['type'] == 'image':
                prompt_text = self.prompts['strategies']['image_default']['prompt']
                prompt_text += f"\nAllowed categories: {valid_cats}\nFilename: {filename}"
                messages.append({
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt_text},
                        {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{digest['content']}"}}
                    ]
                })
            elif digest['type'] == 'text':
                prompt_text = self.prompts['strategies']['text_default']['prompt']
                prompt_text += f"\nAllowed categories: {valid_cats}\nFilename: {filename}\nContent Snippet:\n---\n{digest['content']}\n---"
                messages.append({"role": "user", "content": prompt_text})
            else:
                # Fallback to simple metadata if extraction failed/unsupported
                messages.append({"role": "user", "content": f"Categorize this file based on name and size.\nAllowed categories: {valid_cats}\nFilename: {filename}, Size: {file_path.stat().st_size}"})
        else:
            # Simple metadata prompt
            messages.append({"role": "user", "content": f"Categorize this file based on name and size.\nAllowed categories: {valid_cats}\nFilename: {filename}, Size: {file_path.stat().st_size}"})

        try:
            response = self.client.chat.completions.create(
                model=self.model,
                messages=messages,
                temperature=0.1,
                max_tokens=15
            )
            raw_cat = response.choices[0].message.content if response.choices else ""
            return self._validate_category(raw_cat)
        except Exception as e:
            console.print(f"[dim red]LLM Classification failed for {filename}: {e}[/dim red]")
            return 'Misc'
