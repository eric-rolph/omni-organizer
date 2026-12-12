import os
import sys
import yaml
from pathlib import Path

DEFAULT_CONFIG_PATH = Path(__file__).resolve().parent / "config.yaml"


class Scanner:
    def __init__(self, config_path: str = "config.yaml"):
        cfg = Path(config_path)
        if not cfg.exists() and config_path == "config.yaml" and DEFAULT_CONFIG_PATH.exists():
            cfg = DEFAULT_CONFIG_PATH
        with open(cfg, "r", encoding="utf-8") as f:
            loaded_cfg = yaml.safe_load(f)
        if loaded_cfg is None:
            self.config = {}
        elif isinstance(loaded_cfg, dict):
            self.config = loaded_cfg
        else:
            raise ValueError(f"Config file '{cfg}' must contain a YAML mapping")

        self.system = sys.platform
        self.blacklists = []
        self.blacklist_names = set()

        raw_blacklists_cfg = self.config.get("blacklists")
        blacklists = raw_blacklists_cfg if isinstance(raw_blacklists_cfg, dict) else {}

        if self.system.startswith("win"):
            raw_blacklists = blacklists.get("windows") or []
        elif self.system == "darwin":
            raw_blacklists = blacklists.get("mac") or []
        else:
            raw_blacklists = blacklists.get("linux") or []

        if isinstance(raw_blacklists, (list, tuple, set)):
            for entry in raw_blacklists:
                if not isinstance(entry, str) or not entry.strip():
                    continue
                entry_path = Path(entry)
                if entry_path.is_absolute():
                    self.blacklists.append(entry_path.resolve())
                else:
                    name = entry.lower() if self.system.startswith("win") else entry
                    self.blacklist_names.add(name)

        raw_ignore_dirs = self.config.get("ignore_dirs")
        self.ignore_dirs = set(raw_ignore_dirs) if isinstance(raw_ignore_dirs, (list, tuple, set)) else set()

    def _is_blacklisted(self, path: Path) -> bool:
        """Check if a path is in or under a blacklisted directory."""
        try:
            resolved_path = path.resolve()
            for bl in self.blacklists:
                if bl in resolved_path.parents or resolved_path == bl:
                    return True
            if self.blacklist_names:
                for part in resolved_path.parts:
                    candidate = part.lower() if self.system.startswith("win") else part
                    if candidate in self.blacklist_names:
                        return True
        except (PermissionError, RuntimeError):
            # If we can't resolve it due to permissions, consider it blacklisted
            return True
        return False

    def _is_hidden(self, path: Path) -> bool:
        """Check if a file or directory is hidden."""
        if path.name.startswith('.'):
            return True
        if self.system.startswith('win'):
            try:
                # Basic check for Windows hidden attribute
                import stat
                return bool(path.stat().st_file_attributes & stat.FILE_ATTRIBUTE_HIDDEN)
            except Exception:
                pass
        return False

    def scan(self, directory: str):
        """Yield safe files from the directory."""
        root = Path(directory)
        if not root.exists() or not root.is_dir():
            print(f"Error: Directory {directory} does not exist.")
            return

        for current_dir, dirs, files in os.walk(root):
            current_path = Path(current_dir)
            
            # Modify dirs in-place to prune the search tree
            dirs[:] = [d for d in dirs if d not in self.ignore_dirs and not self._is_hidden(current_path / d)]
            
            if self._is_blacklisted(current_path):
                dirs.clear() # Stop digging into this tree
                continue
                
            for file in files:
                file_path = current_path / file
                if self._is_hidden(file_path):
                    continue
                if self._is_blacklisted(file_path):
                    continue
                
                # Check if it's a symlink to avoid moving links
                if file_path.is_symlink():
                    continue
                    
                yield file_path

if __name__ == "__main__":
    scanner = Scanner()
    count = 0
    for f in scanner.scan("."):
        print(f)
        count += 1
    print(f"Found {count} safe files in current directory.")
