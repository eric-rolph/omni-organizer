import os
import sys
import yaml
from pathlib import Path

class Scanner:
    def __init__(self, config_path: str = "config.yaml"):
        with open(config_path, 'r') as f:
            self.config = yaml.safe_load(f)
        
        self.system = sys.platform
        self.blacklists = []
        
        if self.system.startswith('win'):
            self.blacklists = [Path(p).resolve() for p in self.config['blacklists'].get('windows', [])]
        elif self.system == 'darwin':
            self.blacklists = [Path(p).resolve() for p in self.config['blacklists'].get('mac', [])]
        else:
            self.blacklists = [Path(p).resolve() for p in self.config['blacklists'].get('linux', [])]
            
        self.ignore_dirs = set(self.config.get('ignore_dirs', []))

    def _is_blacklisted(self, path: Path) -> bool:
        """Check if a path is in or under a blacklisted directory."""
        try:
            resolved_path = path.resolve()
            for bl in self.blacklists:
                if bl in resolved_path.parents or resolved_path == bl:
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
