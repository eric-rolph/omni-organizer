# Omni-Organizer

Cross-platform local agentic file organizer that scans directories, classifies files (with optional OpenAI-compatible LLM semantic classification), and safely organizes them via symlinks or moves.

## Features
- **Safe by default:** Supports `--dry-run` previewing, creates symlinks unless `--move` is explicitly passed, and supports safe rollback via `--undo`.
- **Rule + configurable LLM classification:** Combines configurable rules (`config.yaml`) with optional OpenAI-compatible LLM classification (`--use-llm`), deep content/metadata extraction (`--deep-scan`), and strict category validation (unknown or unsafe LLM outputs fall back to `Misc`).
- **SHA-256 deduplication:** Pass `--skip-duplicates` to stream-hash files and skip duplicate content within a run.

## Usage

```bash
# Preview changes without modifying files
python cli.py <source_dir> <destination_dir> --dry-run

# Organize using a custom OpenAI-compatible LLM endpoint and deep scan
python cli.py <source_dir> <destination_dir> --use-llm --deep-scan \
  --base-url http://localhost:11434/v1 --model llama3.2

# Skip duplicate files by SHA-256 content hash
python cli.py <source_dir> <destination_dir> --skip-duplicates

# Use a custom config file
python cli.py <source_dir> <destination_dir> --config /path/to/config.yaml

# Safely roll back a previous run (accepts destination dir or cleaning_report.json)
python cli.py --undo <destination_dir> --dry-run
python cli.py --undo <destination_dir>
```

Pass `--move` only when you are ready to physically move files instead of symlinking.

## LLM Configuration

LLM settings resolve in order of precedence: **CLI flags > environment variables > `config.yaml` > defaults**.

| Setting | CLI Flag | Environment Variable | `config.yaml` Key | Default |
| --- | --- | --- | --- | --- |
| Base URL | `--base-url` | `OMNI_LLM_BASE_URL` | `llm.base_url` | `http://localhost:1234/v1` |
| Model | `--model` | `OMNI_LLM_MODEL` | `llm.model` | `local-model` |
| API Key | — | `OMNI_LLM_API_KEY` | `llm.api_key` | `lm-studio` |

## License
MIT — see [LICENSE](LICENSE).
