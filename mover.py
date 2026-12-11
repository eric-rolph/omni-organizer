import os
import shutil
import json
from pathlib import Path
from datetime import datetime

class Mover:
    def __init__(self, output_dir: str, use_symlinks: bool = True):
        self.output_dir = Path(output_dir)
        self.use_symlinks = use_symlinks
        self.transaction_log = self.output_dir / "transaction.log"
        self.report_file = self.output_dir / "cleaning_report.json"

        self.report = {
            "summary": {},
            "skipped_files": [],
            "moved_files": []
        }

    def _sanitize_category(self, category: str) -> str:
        cleaned = "".join(c for c in str(category) if c.isalnum() or c in ("_", "-", " ")).strip()
        return cleaned or "Misc"

    def _get_unique_path(self, target_dir: Path, original_name: str) -> Path:
        """Handle filename collisions by appending (1), (2), etc."""
        base_path = target_dir / original_name
        if not (base_path.exists() or base_path.is_symlink()):
            return base_path

        stem = base_path.stem
        suffix = base_path.suffix

        counter = 1
        while True:
            new_path = target_dir / f"{stem} ({counter}){suffix}"
            if not (new_path.exists() or new_path.is_symlink()):
                return new_path
            counter += 1

    def move_file(self, src: Path, category: str, dry_run: bool = False):
        """Move or symlink a file into its category folder."""
        safe_category = self._sanitize_category(category)
        cat_dir = self.output_dir / safe_category

        if not dry_run:
            cat_dir.mkdir(parents=True, exist_ok=True)

        dest = self._get_unique_path(cat_dir, src.name)

        try:
            if not dry_run:
                if self.use_symlinks:
                    os.symlink(src.resolve(), dest)
                else:
                    shutil.move(str(src), str(dest))

                # Log transaction
                with open(self.transaction_log, 'a', encoding='utf-8') as f:
                    action = "SYMLINK" if self.use_symlinks else "MOVE"
                    f.write(f"[{datetime.now().isoformat()}] {action}: {src} -> {dest}\n")

            # Update report
            self.report["summary"][safe_category] = self.report["summary"].get(safe_category, 0) + 1
            self.report["moved_files"].append({
                "source": str(src),
                "destination": str(dest),
                "category": safe_category
            })

        except Exception as e:
            self.report["skipped_files"].append({
                "source": str(src),
                "error": str(e)
            })

    def save_report(self, dry_run: bool = False):
        if dry_run:
            return

        self.output_dir.mkdir(parents=True, exist_ok=True)
        with open(self.report_file, 'w', encoding='utf-8') as f:
            json.dump(self.report, f, indent=2)
