# Omni-Organizer

Cross-platform local agentic file organizer that scans directories, classifies files (with optional local LLM semantic classification via LM Studio), and safely organizes them via symlinks or moves.

## Features
- **Safe by default:** Supports `--dry-run` previewing and creates symlinks unless `--move` is explicitly passed.
- **Rule + LLM classification:** Combines configurable rules (`config.yaml`) with optional local LLM classification (`--use-llm`) and deep content/metadata extraction (`--deep-scan`).

## Usage

```bash
python cli.py <source_dir> <destination_dir> --dry-run
python cli.py <source_dir> <destination_dir> --use-llm --deep-scan
```

Pass `--move` only when you are ready to physically move files instead of symlinking.

## License
MIT — see [LICENSE](LICENSE).
