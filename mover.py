import os
import shutil
import json
import hashlib
import tempfile
from pathlib import Path
from datetime import datetime


def _normalize_resolved(path: Path) -> str:
    """Resolve a path (without requiring existence) and normalize across OSes."""
    resolved = str(path.resolve(strict=False))
    if resolved.startswith("\\\\?\\UNC\\"):
        resolved = "\\\\" + resolved[8:]
    elif resolved.startswith("\\\\?\\"):
        resolved = resolved[4:]
    return os.path.normcase(os.path.normpath(resolved))


def _symlink_points_to(link_path: Path, expected_source: Path) -> bool:
    """Return True iff link_path is a symlink whose target resolves to expected_source."""
    try:
        raw_target = os.readlink(link_path)
    except OSError:
        return False
    if raw_target.startswith("\\\\?\\UNC\\"):
        raw_target = "\\\\" + raw_target[8:]
    elif raw_target.startswith("\\\\?\\"):
        raw_target = raw_target[4:]
    target_path = Path(raw_target)
    if not target_path.is_absolute():
        target_path = link_path.parent / target_path
    try:
        return _normalize_resolved(target_path) == _normalize_resolved(expected_source)
    except OSError:
        return False


def _parse_legacy_transaction_modes(log_path: Path) -> dict[str, set[str]]:
    """Best-effort parse of destination -> {'symlink'|'move'} from transaction.log."""
    modes: dict[str, set[str]] = {}
    if not log_path.exists() or not log_path.is_file():
        return modes
    try:
        with open(log_path, "r", encoding="utf-8") as f:
            for line in f:
                if "] SYMLINK: " in line and " -> " in line:
                    dest_str = line.rsplit(" -> ", 1)[1].strip()
                    modes.setdefault(_normalize_resolved(Path(dest_str)), set()).add("symlink")
                elif "] MOVE: " in line and " -> " in line:
                    dest_str = line.rsplit(" -> ", 1)[1].strip()
                    modes.setdefault(_normalize_resolved(Path(dest_str)), set()).add("move")
    except OSError:
        pass
    return modes


class Mover:
    def __init__(self, output_dir: str, use_symlinks: bool = True, skip_duplicates: bool = False):
        self.output_dir = Path(output_dir)
        self.use_symlinks = use_symlinks
        self.mode = "symlink" if use_symlinks else "move"
        self.skip_duplicates = skip_duplicates
        self._seen_hashes: dict[str, str] = {}
        self.transaction_log = self.output_dir / "transaction.log"
        self.report_file = self.output_dir / "cleaning_report.json"
        self._prior_report_loaded = False
        self._prior_report: dict | None = None

        self.report = {
            "mode": self.mode,
            "summary": {},
            "skipped_files": [],
            "moved_files": []
        }

    @staticmethod
    def compute_sha256(path: Path, chunk_size: int = 65536) -> str:
        """Stream-hash a file with SHA-256 in fixed-size chunks."""
        hasher = hashlib.sha256()
        with open(path, "rb") as f:
            while chunk := f.read(chunk_size):
                hasher.update(chunk)
        return hasher.hexdigest()

    def find_duplicate(self, src: Path) -> tuple[str, str | None]:
        """Compute SHA-256 of src and return (hash, original_source_or_None)."""
        file_hash = self.compute_sha256(src)
        return file_hash, self._seen_hashes.get(file_hash)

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

    def record_skipped(
        self,
        src: Path,
        *,
        reason: str | None = None,
        error: str | None = None,
        dry_run: bool = False,
    ):
        entry = {"source": str(src)}
        if reason is not None:
            entry["reason"] = reason
        if error is not None:
            entry["error"] = error
        self.report["skipped_files"].append(entry)
        self.save_report(dry_run=dry_run)

    def move_file(self, src: Path, category: str, dry_run: bool = False, _file_hash: str | None = None):
        """Move or symlink a file into its category folder."""
        file_hash = _file_hash
        if self.skip_duplicates:
            try:
                if file_hash is None:
                    file_hash = self.compute_sha256(src)
            except Exception as e:
                self.record_skipped(src, error=str(e), dry_run=dry_run)
                return
            if file_hash in self._seen_hashes:
                self.record_skipped(
                    src,
                    reason=f"duplicate of {self._seen_hashes[file_hash]}",
                    dry_run=dry_run,
                )
                return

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

            if self.skip_duplicates and file_hash is not None:
                self._seen_hashes[file_hash] = str(src)

            # Update report
            self.report["summary"][safe_category] = self.report["summary"].get(safe_category, 0) + 1
            self.report["moved_files"].append({
                "source": str(src),
                "destination": str(dest),
                "category": safe_category,
                "mode": self.mode,
            })

        except Exception as e:
            self.report["skipped_files"].append({
                "source": str(src),
                "error": str(e)
            })

        self.save_report(dry_run=dry_run)

    def _load_prior_report(self) -> dict | None:
        if not self.report_file.exists() or not self.report_file.is_file():
            return None
        try:
            with open(self.report_file, "r", encoding="utf-8") as f:
                data = json.load(f)
            return data if isinstance(data, dict) else None
        except (OSError, json.JSONDecodeError):
            return None

    @staticmethod
    def _merge_reports(prior: dict | None, current: dict) -> dict:
        if prior is None:
            return current

        prior_mode = prior.get("mode")
        prior_moved = prior.get("moved_files") if isinstance(prior.get("moved_files"), list) else []
        current_moved = current.get("moved_files", [])

        current_dests = {
            _normalize_resolved(Path(entry["destination"]))
            for entry in current_moved
            if isinstance(entry, dict)
            and isinstance(entry.get("destination"), str)
            and entry["destination"].strip()
        }

        merged_moved = []
        superseded_counts: dict[str, int] = {}
        for entry in prior_moved:
            if not isinstance(entry, dict):
                continue
            dest_val = entry.get("destination")
            if isinstance(dest_val, str) and dest_val.strip():
                if _normalize_resolved(Path(dest_val)) in current_dests:
                    cat = entry.get("category")
                    if isinstance(cat, str) and cat:
                        superseded_counts[cat] = superseded_counts.get(cat, 0) + 1
                    continue
            entry_copy = dict(entry)
            if "mode" not in entry_copy and prior_mode:
                entry_copy["mode"] = prior_mode
            merged_moved.append(entry_copy)
        merged_moved.extend(current_moved)

        merged_summary: dict[str, int] = {}
        raw_prior_summary = prior.get("summary")
        if isinstance(raw_prior_summary, dict):
            for cat, count in raw_prior_summary.items():
                if isinstance(cat, str) and isinstance(count, int) and not isinstance(count, bool):
                    merged_summary[cat] = count
        for cat, removed in superseded_counts.items():
            if cat in merged_summary:
                remaining = merged_summary[cat] - removed
                if remaining > 0:
                    merged_summary[cat] = remaining
                else:
                    del merged_summary[cat]
        for cat, count in current.get("summary", {}).items():
            merged_summary[cat] = merged_summary.get(cat, 0) + count

        prior_skipped = prior.get("skipped_files") if isinstance(prior.get("skipped_files"), list) else []
        merged_skipped = list(prior_skipped) + list(current.get("skipped_files", []))

        return {
            "mode": current["mode"],
            "summary": merged_summary,
            "skipped_files": merged_skipped,
            "moved_files": merged_moved,
        }

    def save_report(self, dry_run: bool = False):
        if dry_run:
            return

        self.output_dir.mkdir(parents=True, exist_ok=True)
        if not self._prior_report_loaded:
            self._prior_report = self._load_prior_report()
            self._prior_report_loaded = True

        payload = self._merge_reports(self._prior_report, self.report)
        fd, tmp_path = tempfile.mkstemp(
            prefix=f".{self.report_file.name}.",
            suffix=".tmp",
            dir=str(self.output_dir),
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(payload, f, indent=2)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp_path, self.report_file)
        except BaseException:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
            raise

    @staticmethod
    def undo(report_path: str | Path, dry_run: bool = False) -> dict:
        """Safely roll back a previous run from cleaning_report.json or its output directory."""
        target = Path(report_path)
        report_file = target / "cleaning_report.json" if target.is_dir() else target

        if not report_file.exists() or not report_file.is_file():
            raise FileNotFoundError(f"Cleaning report not found: {report_file}")

        with open(report_file, "r", encoding="utf-8") as f:
            report_data = json.load(f)

        if not isinstance(report_data, dict) or not isinstance(report_data.get("moved_files"), list):
            raise ValueError(f"Invalid cleaning report format: {report_file}")

        top_level_mode = report_data.get("mode")
        transaction_log = report_file.parent / "transaction.log"
        legacy_modes = None

        summary = {
            "report": str(report_file),
            "dry_run": dry_run,
            "restored": [],
            "removed": [],
            "skipped": [],
        }

        for entry in reversed(report_data["moved_files"]):
            if not isinstance(entry, dict):
                summary["skipped"].append({
                    "source": None,
                    "destination": None,
                    "reason": "malformed report entry",
                })
                continue

            raw_src = entry.get("source")
            raw_dest = entry.get("destination")
            if (
                not isinstance(raw_src, str)
                or not raw_src.strip()
                or not isinstance(raw_dest, str)
                or not raw_dest.strip()
            ):
                summary["skipped"].append({
                    "source": raw_src,
                    "destination": raw_dest,
                    "reason": "malformed report entry",
                })
                continue

            src = Path(raw_src)
            dest = Path(raw_dest)
            raw_mode = entry.get("mode") or top_level_mode

            if raw_mode is None:
                # Backward compatibility with older reports that omitted 'mode'
                if dest.is_symlink():
                    mode = "symlink"
                elif not dest.exists():
                    summary["skipped"].append({
                        "source": str(src),
                        "destination": str(dest),
                        "reason": "destination does not exist",
                    })
                    continue
                elif src.exists() or src.is_symlink():
                    summary["skipped"].append({
                        "source": str(src),
                        "destination": str(dest),
                        "reason": "ambiguous legacy report entry: source already exists",
                    })
                    continue
                else:
                    if legacy_modes is None:
                        legacy_modes = _parse_legacy_transaction_modes(transaction_log)
                    logged = legacy_modes.get(_normalize_resolved(dest), set())
                    if len(logged) > 1:
                        summary["skipped"].append({
                            "source": str(src),
                            "destination": str(dest),
                            "reason": "ambiguous legacy report entry",
                        })
                        continue
                    if logged == {"symlink"}:
                        summary["skipped"].append({
                            "source": str(src),
                            "destination": str(dest),
                            "reason": "destination is not a symlink",
                        })
                        continue
                    mode = "move"
            else:
                mode = str(raw_mode).strip().lower()

            if mode == "symlink":
                if not dest.is_symlink():
                    reason = "destination is not a symlink" if dest.exists() else "destination does not exist"
                    summary["skipped"].append({
                        "source": str(src),
                        "destination": str(dest),
                        "reason": reason,
                    })
                    continue
                if not _symlink_points_to(dest, src):
                    summary["skipped"].append({
                        "source": str(src),
                        "destination": str(dest),
                        "reason": "symlink target does not match source",
                    })
                    continue
                try:
                    if not dry_run:
                        dest.unlink()
                        try:
                            with open(transaction_log, "a", encoding="utf-8") as f:
                                f.write(f"[{datetime.now().isoformat()}] UNDO SYMLINK: removed {dest} (target {src})\n")
                        except OSError:
                            pass
                    summary["removed"].append({
                        "source": str(src),
                        "destination": str(dest),
                    })
                except Exception as e:
                    summary["skipped"].append({
                        "source": str(src),
                        "destination": str(dest),
                        "reason": str(e),
                    })
            elif mode == "move":
                if dest.is_symlink():
                    summary["skipped"].append({
                        "source": str(src),
                        "destination": str(dest),
                        "reason": "destination is a symlink, refusing to move",
                    })
                    continue
                if not dest.exists():
                    summary["skipped"].append({
                        "source": str(src),
                        "destination": str(dest),
                        "reason": "destination does not exist",
                    })
                    continue
                if not dest.is_file():
                    summary["skipped"].append({
                        "source": str(src),
                        "destination": str(dest),
                        "reason": "destination is not a regular file",
                    })
                    continue
                if src.exists() or src.is_symlink():
                    summary["skipped"].append({
                        "source": str(src),
                        "destination": str(dest),
                        "reason": "source already exists",
                    })
                    continue
                try:
                    if not dry_run:
                        src.parent.mkdir(parents=True, exist_ok=True)
                        shutil.move(str(dest), str(src))
                        try:
                            with open(transaction_log, "a", encoding="utf-8") as f:
                                f.write(f"[{datetime.now().isoformat()}] UNDO MOVE: {dest} -> {src}\n")
                        except OSError:
                            pass
                    summary["restored"].append({
                        "source": str(src),
                        "destination": str(dest),
                    })
                except Exception as e:
                    summary["skipped"].append({
                        "source": str(src),
                        "destination": str(dest),
                        "reason": str(e),
                    })
            else:
                summary["skipped"].append({
                    "source": str(src),
                    "destination": str(dest),
                    "reason": f"unsupported mode: {mode}",
                })

        return summary
