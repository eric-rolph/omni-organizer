import sys
from pathlib import Path
from unittest.mock import patch

import yaml

from scanner import Scanner


def _write_config(path: Path, blacklists=None, ignore_dirs=None) -> Path:
    config = {
        "blacklists": blacklists
        or {
            "windows": ["C:\\Windows", "System Volume Information"],
            "mac": ["/System", ".Trash"],
            "linux": ["/etc", "/usr"],
        },
        "ignore_dirs": ignore_dirs if ignore_dirs is not None else [".git", "node_modules", "__pycache__"],
        "categories": {},
    }
    cfg_file = path / "config.yaml"
    cfg_file.write_text(yaml.safe_dump(config), encoding="utf-8")
    return cfg_file


def test_scan_yields_regular_files_and_skips_ignored_and_hidden(tmp_path):
    cfg = _write_config(tmp_path)
    root = tmp_path / "workspace"
    root.mkdir()

    normal = root / "notes.txt"
    normal.write_text("hello", encoding="utf-8")
    nested_dir = root / "sub"
    nested_dir.mkdir()
    nested = nested_dir / "photo.png"
    nested.write_bytes(b"png")

    (root / ".hidden_file").write_text("secret", encoding="utf-8")
    hidden_dir = root / ".hidden_dir"
    hidden_dir.mkdir()
    (hidden_dir / "inside.txt").write_text("nope", encoding="utf-8")

    git_dir = root / ".git"
    git_dir.mkdir()
    (git_dir / "config").write_text("git", encoding="utf-8")

    nm_dir = root / "node_modules"
    nm_dir.mkdir()
    (nm_dir / "pkg.js").write_text("js", encoding="utf-8")

    scanner = Scanner(str(cfg))
    found = sorted(scanner.scan(str(root)))

    assert found == sorted([normal, nested])


def test_scan_skips_symlinks(tmp_path):
    cfg = _write_config(tmp_path)
    root = tmp_path / "workspace"
    root.mkdir()

    real_file = root / "real.txt"
    real_file.write_text("data", encoding="utf-8")
    fake_link = root / "link.txt"
    fake_link.write_text("placeholder", encoding="utf-8")

    scanner = Scanner(str(cfg))
    orig_is_symlink = Path.is_symlink

    def fake_is_symlink(self):
        if self == fake_link:
            return True
        return orig_is_symlink(self)

    with patch.object(Path, "is_symlink", fake_is_symlink):
        found = list(scanner.scan(str(root)))

    assert found == [real_file]


def test_scan_respects_absolute_and_named_blacklists(tmp_path):
    blocked_abs = tmp_path / "blocked_abs"
    blocked_abs.mkdir()
    (blocked_abs / "secret.txt").write_text("no", encoding="utf-8")

    root = tmp_path / "scan_root"
    root.mkdir()
    keep = root / "keep.txt"
    keep.write_text("yes", encoding="utf-8")

    named_blocked = root / "DangerZone"
    named_blocked.mkdir()
    (named_blocked / "skip.txt").write_text("no", encoding="utf-8")

    platform_key = "windows" if sys.platform.startswith("win") else ("mac" if sys.platform == "darwin" else "linux")
    cfg = _write_config(
        tmp_path,
        blacklists={
            "windows": [str(blocked_abs), "DangerZone"] if platform_key == "windows" else [],
            "mac": [str(blocked_abs), "DangerZone"] if platform_key == "mac" else [],
            "linux": [str(blocked_abs), "DangerZone"] if platform_key == "linux" else [],
        },
    )

    scanner = Scanner(str(cfg))
    assert list(scanner.scan(str(blocked_abs))) == []
    assert list(scanner.scan(str(root))) == [keep]


def test_scan_nonexistent_directory_yields_nothing(tmp_path):
    cfg = _write_config(tmp_path)
    scanner = Scanner(str(cfg))
    assert list(scanner.scan(str(tmp_path / "does_not_exist"))) == []


def test_is_blacklisted_returns_true_on_permission_error(tmp_path):
    cfg = _write_config(tmp_path)
    scanner = Scanner(str(cfg))
    target = tmp_path / "locked"

    with patch.object(Path, "resolve", side_effect=PermissionError("denied")):
        assert scanner._is_blacklisted(target) is True


def test_scanner_loads_default_config_from_other_cwd(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    scanner = Scanner()
    assert ".git" in scanner.ignore_dirs
