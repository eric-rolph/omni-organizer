import yaml
import mimetypes
from pathlib import Path
from openai import OpenAI
from rich.console import Console

console = Console()

class Classifier:
    def __init__(self, config_path: str = "config.yaml", use_llm: bool = False):
        with open(config_path, 'r') as f:
            self.config = yaml.safe_load(f)
            
        self.use_llm = use_llm
        self.categories = self.config.get('categories', {})
        self.ext_to_cat = {}
        for cat, exts in self.categories.items():
            for ext in exts:
                self.ext_to_cat[ext.lower()] = cat

        if self.use_llm:
            try:
                self.client = OpenAI(base_url="http://localhost:1234/v1", api_key="lm-studio")
            except Exception as e:
                console.print(f"[red]Failed to initialize LLM client: {e}[/red]")
                self.use_llm = False

    def classify(self, file_path: Path) -> str:
        """Categorize a file into a logical bucket."""
        ext = file_path.suffix.lower()
        
        # Fast path 1: Predefined mapping
        if ext in self.ext_to_cat:
            return self.ext_to_cat[ext]
            
        # Fast path 2: Mimetype guesswork
        mime_type, _ = mimetypes.guess_type(str(file_path))
        if mime_type:
            if mime_type.startswith('image/'): return 'Images'
            if mime_type.startswith('video/') or mime_type.startswith('audio/'): return 'Media'
            if mime_type.startswith('text/'): return 'Documents'
            
        # Agentic path: If LLM is enabled and file is ambiguous
        if self.use_llm:
            return self._ask_llm(file_path)
            
        # Fallback
        return 'Misc'

    def _ask_llm(self, file_path: Path) -> str:
        """Use Ornith LLM to intelligently categorize unknown files."""
        # Simple metadata prompt
        filename = file_path.name
        size = file_path.stat().st_size
        
        valid_cats = list(self.categories.keys()) + ['Misc']
        
        prompt = (
            f"Categorize the following file into EXACTLY ONE of these categories: {', '.join(valid_cats)}.\n"
            f"Filename: {filename}\n"
            f"Size: {size} bytes\n"
            f"Respond ONLY with the category name. No other text."
        )
        
        try:
            response = self.client.chat.completions.create(
                model="ornith-1.0-35b-nvfp4-mtp",
                messages=[
                    {"role": "system", "content": "You are a precise file categorization agent. Output only the exact category name."},
                    {"role": "user", "content": prompt}
                ],
                temperature=0.1,
                max_tokens=10
            )
            cat = response.choices[0].message.content.strip()
            
            # Clean up response in case it hallucinated punctuation
            cat = "".join(c for c in cat if c.isalnum() or c.isspace())
            
            if cat in valid_cats:
                return cat
            else:
                return 'Misc'
        except Exception as e:
            console.print(f"[dim red]LLM Classification failed for {filename}: {e}[/dim red]")
            return 'Misc'
