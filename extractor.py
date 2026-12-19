import os
import base64
from pathlib import Path
from pypdf import PdfReader
from docx import Document
from mutagen import File as MutagenFile
from PIL import Image
from rich.console import Console

console = Console()

class Extractor:
    def __init__(
        self,
        max_text_lines: int = 50,
        image_max_size: tuple = (512, 512),
        max_text_chars: int = 8000,
    ):
        self.max_text_lines = max_text_lines
        self.image_max_size = image_max_size
        self.max_text_chars = max_text_chars

    def _extract_text_pdf(self, path: Path) -> str:
        try:
            reader = PdfReader(path)
            if len(reader.pages) == 0:
                return ""
            return (reader.pages[0].extract_text() or "")[:2000]
        except Exception:
            return ""

    def _extract_text_docx(self, path: Path) -> str:
        try:
            doc = Document(path)
            text = "\n".join([p.text for p in doc.paragraphs[:self.max_text_lines]])
            return text[:2000]
        except Exception:
            return ""

    def _extract_text_plain(self, path: Path) -> str:
        try:
            with open(path, 'r', encoding='utf-8') as f:
                chunks = []
                remaining = max(0, self.max_text_chars)
                for _ in range(self.max_text_lines):
                    if remaining <= 0:
                        break
                    line = f.readline(remaining)
                    if not line:
                        break
                    chunks.append(line)
                    remaining -= len(line)
                return "".join(chunks)[:max(0, self.max_text_chars)]
        except Exception:
            return ""

    def _extract_audio_metadata(self, path: Path) -> str:
        try:
            audio = MutagenFile(path)
            if audio is None:
                return ""
            
            # Try to grab tags
            info = []
            if audio.tags:
                for k, v in list(audio.tags.items())[:10]:
                    info.append(f"{k}: {v}")
            return "\n".join(info)
        except Exception:
            return ""

    def _extract_image_b64(self, path: Path) -> str:
        try:
            # We resize the image before base64 encoding to save tokens
            with Image.open(path) as img:
                img.thumbnail(self.image_max_size)
                # Save to a temporary bytes buffer
                import io
                buffered = io.BytesIO()
                # Always convert to RGB to avoid alpha/palette/CMYK issues with JPEG
                if img.mode != "RGB":
                    img = img.convert("RGB")
                img.save(buffered, format="JPEG")
                return base64.b64encode(buffered.getvalue()).decode('utf-8')
        except Exception as e:
            console.print(f"[dim red]Failed to extract image {path.name}: {e}[/dim red]")
            return None

    def digest(self, path: Path) -> dict:
        """Returns a dict with 'type' (text/image/audio) and 'content'"""
        ext = path.suffix.lower()
        
        # 1. Try Documents
        if ext == '.pdf':
            return {'type': 'text', 'content': self._extract_text_pdf(path)}
        if ext == '.docx':
            return {'type': 'text', 'content': self._extract_text_docx(path)}
            
        # 2. Try Images
        if ext in ['.jpg', '.jpeg', '.png', '.webp', '.bmp']:
            b64 = self._extract_image_b64(path)
            if b64:
                return {'type': 'image', 'content': b64}
                
        # 3. Try Audio
        if ext in ['.mp3', '.wav', '.flac', '.ogg', '.m4a']:
            return {'type': 'text', 'content': self._extract_audio_metadata(path)}
            
        # 4. Fallback to Plain Text (Code, TXT, etc)
        # We try to read it as utf-8. If it fails (it's binary), we just return empty.
        text = self._extract_text_plain(path)
        if text.strip():
            return {'type': 'text', 'content': text}
            
        return {'type': 'none', 'content': None}
