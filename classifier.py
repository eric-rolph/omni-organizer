import yaml
import mimetypes
from pathlib import Path
from openai import OpenAI
from rich.console import Console
from extractor import Extractor

console = Console()
_MODULE_DIR = Path(__file__).resolve().parent


class Classifier:
    def __init__(
        self,
        config_path: str = "config.yaml",
        use_llm: bool = False,
        deep_scan: bool = False,
        prompts_path: str = "prompts.yaml",
    ):
        cfg = Path(config_path)
        if not cfg.exists() and config_path == "config.yaml" and (_MODULE_DIR / "config.yaml").exists():
            cfg = _MODULE_DIR / "config.yaml"
        with open(cfg, "r", encoding="utf-8") as f:
            self.config = yaml.safe_load(f)

        prompts = Path(prompts_path)
        if not prompts.exists() and prompts_path == "prompts.yaml":
            if (cfg.resolve().parent / "prompts.yaml").exists():
                prompts = cfg.resolve().parent / "prompts.yaml"
            elif (_MODULE_DIR / "prompts.yaml").exists():
                prompts = _MODULE_DIR / "prompts.yaml"
        with open(prompts, "r", encoding="utf-8") as f:
            self.prompts = yaml.safe_load(f)
            
        self.use_llm = use_llm
        self.deep_scan = deep_scan
        if self.deep_scan:
            self.use_llm = True # Deep scan requires LLM
            self.extractor = Extractor()
            
        self.categories = self.config.get('categories', {})
        self.ext_to_cat = {}
        for cat, exts in self.categories.items():
            for ext in exts:
                self.ext_to_cat[ext.lower()] = cat

        if self.use_llm:
            try:
                # Use standard OpenAI endpoint or local LM Studio
                self.client = OpenAI(base_url="http://localhost:1234/v1", api_key="lm-studio")
            except Exception as e:
                console.print(f"[red]Failed to initialize LLM client: {e}[/red]")
                self.use_llm = False
                self.deep_scan = False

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
        
        system_prompt = self.prompts['strategies']['default']['system_prompt']
        messages = [{"role": "system", "content": system_prompt}]
        
        if self.deep_scan:
            digest = self.extractor.digest(file_path)
            
            if digest['type'] == 'image':
                prompt_text = self.prompts['strategies']['image_default']['prompt']
                prompt_text += f"\nFilename: {filename}"
                messages.append({
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt_text},
                        {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{digest['content']}"}}
                    ]
                })
            elif digest['type'] == 'text':
                prompt_text = self.prompts['strategies']['text_default']['prompt']
                prompt_text += f"\nFilename: {filename}\nContent Snippet:\n---\n{digest['content']}\n---"
                messages.append({"role": "user", "content": prompt_text})
            else:
                # Fallback to simple metadata if extraction failed/unsupported
                valid_cats = list(self.categories.keys()) + ['Misc']
                messages.append({"role": "user", "content": f"Categorize this file based on name and size into one of {valid_cats}. Filename: {filename}, Size: {file_path.stat().st_size}"})
        else:
            # Simple metadata prompt
            valid_cats = list(self.categories.keys()) + ['Misc']
            messages.append({"role": "user", "content": f"Categorize this file based on name and size into one of {valid_cats}. Filename: {filename}, Size: {file_path.stat().st_size}"})
            
        try:
            # For vision we might need a specific vision model if configured, but we will pass it to the default endpoint
            response = self.client.chat.completions.create(
                model="ornith-1.0-35b-nvfp4-mtp", # Assume the local model supports vision, or it will ignore the image
                messages=messages,
                temperature=0.1,
                max_tokens=15
            )
            cat = (response.choices[0].message.content or "").strip()
            # Clean up response
            cat = "".join(c for c in cat if c.isalnum() or c in ("_", "-"))
            if not cat: return 'Misc'
            return cat
        except Exception as e:
            console.print(f"[dim red]LLM Classification failed for {filename}: {e}[/dim red]")
            return 'Misc'
