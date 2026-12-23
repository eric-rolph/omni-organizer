# Omni-Organizer

A command-line tool that sorts the files in a folder into category folders such as Images, Documents and Code. It works on Windows, macOS and Linux.

It is careful by default:

- **Your files stay where they are.** It fills the destination with symlinks (shortcuts to the originals) unless you pass `--move`.
- **Preview first.** `--dry-run` shows what would happen and changes nothing.
- **Undo.** `--undo` removes the links, or moves the files back.

## Quick start

You need Python (the automated tests run on 3.11 and 3.12).

```bash
git clone https://github.com/eric-rolph/omni-organizer.git
cd omni-organizer
pip install -r requirements.txt

# Preview: counts per category, no changes
python cli.py <source_dir> <destination_dir> --dry-run

# Sort with symlinks
python cli.py <source_dir> <destination_dir>
```

On Windows, creating symlinks needs Developer Mode or an administrator terminal. Files that can't be linked are listed as skipped.

## Before you use `--move`

Pass `--move` only when you are ready to physically move files instead of symlinking.

- Subfolders are searched too, and everything lands directly in its category folder. The original folder layout is not kept, so don't point it at a software project.
- If a name is already taken, the file gets a number: `photo (1).jpg`. Nothing is overwritten.
- Use full paths. The report stores paths as you typed them, so with relative paths `--undo` only works from the same folder.

## Undo

```bash
# Preview, then roll back (accepts the destination folder or its cleaning_report.json)
python cli.py --undo <destination_dir> --dry-run
python cli.py --undo <destination_dir>
```

The report, `cleaning_report.json` in the destination, collects every run into that folder, and `--undo` reverses all of them. Keep the file until you are sure. If something is already at a file's original location, that file is skipped and listed, not overwritten.

## Features

- **Rules.** `config.yaml` maps file extensions to categories. Edit it, or pass your own with `--config /path/to/config.yaml`. Files that match nothing go to `Misc`.
- **Optional language model.** `--use-llm` asks a model about files the rules don't cover, sending the name and size. `--deep-scan` asks about every file and also sends some of its content: opening text, audio tags or a small copy of the image. Answers outside your category list become `Misc`.
- **Duplicates.** `--skip-duplicates` compares files by SHA-256 hash and skips repeats within a run.
- **Skipped files.** Hidden files, existing symlinks, system folders and development folders such as `.git` and `node_modules` are left alone. The lists are in `config.yaml`.

## LLM configuration

Works with any OpenAI-compatible server. The default address is on your own computer (LM Studio's usual port). With a hosted service, the names and content described above leave your machine. A dry run contacts the model too.

```bash
python cli.py <source_dir> <destination_dir> --dry-run --use-llm --deep-scan \
  --base-url http://localhost:11434/v1 --model llama3.2
```

Settings are used in this order: **command-line flags, environment variables, `config.yaml`, defaults**.

| Setting | CLI flag | Environment variable | `config.yaml` key | Default |
| --- | --- | --- | --- | --- |
| Base URL | `--base-url` | `OMNI_LLM_BASE_URL` | `llm.base_url` | `http://localhost:1234/v1` |
| Model | `--model` | `OMNI_LLM_MODEL` | `llm.model` | `local-model` |
| API key | — | `OMNI_LLM_API_KEY` | `llm.api_key` | `lm-studio` |

Deep scan sends pictures as images, so it needs a model that can read them.

## License

MIT. See [LICENSE](LICENSE).
