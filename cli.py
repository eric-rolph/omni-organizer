import argparse
import json
import sys
from pathlib import Path
from rich.console import Console
from rich.progress import track

from scanner import Scanner
from classifier import Classifier
from mover import Mover

console = Console()


def main(argv=None):
    parser = argparse.ArgumentParser(description="Omni-Organizer: Cross-platform Agentic File Organizer")
    parser.add_argument("source", nargs="?", help="Source directory or drive to scan")
    parser.add_argument("destination", nargs="?", help="Destination directory for organized files")
    parser.add_argument("--dry-run", action="store_true", help="Print what would happen without modifying anything")
    parser.add_argument("--use-llm", action="store_true", help="Use configured OpenAI-compatible LLM for ambiguous files")
    parser.add_argument("--deep-scan", action="store_true", help="Extract text/images/metadata to semantic sort (Implies --use-llm)")
    parser.add_argument("--move", action="store_true", help="Physically move files instead of Symlinking (DANGEROUS)")
    parser.add_argument("--config", default="config.yaml", help="Path to YAML configuration file")
    parser.add_argument("--base-url", default=None, help="Override LLM OpenAI-compatible base URL")
    parser.add_argument("--model", default=None, help="Override LLM model name")
    parser.add_argument(
        "--undo",
        metavar="REPORT_OR_DIR",
        default=None,
        help="Safely roll back a previous run from cleaning_report.json or its destination directory",
    )
    parser.add_argument(
        "--skip-duplicates",
        action="store_true",
        help="Skip duplicate files with identical SHA-256 content",
    )

    args = parser.parse_args(argv)

    if args.undo is not None:
        if not args.undo.strip():
            parser.error("--undo requires a non-empty report file or directory path")

        incompatible = []
        if args.source is not None:
            incompatible.append("source")
        if args.destination is not None:
            incompatible.append("destination")
        if args.move:
            incompatible.append("--move")
        if args.use_llm:
            incompatible.append("--use-llm")
        if args.deep_scan:
            incompatible.append("--deep-scan")
        if args.skip_duplicates:
            incompatible.append("--skip-duplicates")
        if args.base_url is not None:
            incompatible.append("--base-url")
        if args.model is not None:
            incompatible.append("--model")
        if args.config != "config.yaml":
            incompatible.append("--config")
        if incompatible:
            parser.error(
                f"--undo cannot be combined with: {', '.join(incompatible)} (only --dry-run is allowed)"
            )

        console.print("[bold cyan]Omni-Organizer undo starting...[/bold cyan]")
        console.print(f"Target: {args.undo}")
        console.print(f"Mode: {'DRY RUN' if args.dry_run else 'UNDO'}")
        print("-" * 50)
        try:
            summary = Mover.undo(args.undo, dry_run=args.dry_run)
        except (OSError, ValueError, json.JSONDecodeError) as e:
            console.print(f"[red]Error: {e}[/red]")
            sys.exit(1)

        console.print("\n[bold green]Undo Complete![/bold green]")
        if args.dry_run:
            console.print("[dim]This was a dry run. No files or symlinks were modified.[/dim]")
        console.print(f"  - Restored (moved back): {len(summary['restored'])}")
        console.print(f"  - Removed (symlinks): {len(summary['removed'])}")
        console.print(f"  - Skipped: {len(summary['skipped'])}")
        for item in summary["skipped"]:
            console.print(f"    [yellow]Skipped {item.get('destination')}: {item.get('reason')}[/yellow]")
        return

    if not args.source or not args.destination:
        parser.error("source and destination are required unless --undo is specified")

    src = Path(args.source)
    if not src.exists():
        console.print(f"[red]Error: Source path '{src}' does not exist.[/red]")
        sys.exit(1)

    if args.config != "config.yaml" and not Path(args.config).exists():
        console.print(f"[red]Error: Config file '{args.config}' does not exist.[/red]")
        sys.exit(1)

    console.print("[bold cyan]Omni-Organizer starting...[/bold cyan]")
    console.print(f"Source: {src}")
    console.print(f"Destination: {args.destination}")
    console.print(f"Mode: {'DRY RUN' if args.dry_run else ('MOVE' if args.move else 'SYMLINK')}")
    console.print(f"LLM Enabled: {args.use_llm or args.deep_scan}")
    console.print(f"Deep Scan: {args.deep_scan}")
    console.print(f"Skip Duplicates: {args.skip_duplicates}")

    scanner = Scanner(config_path=args.config)
    classifier = Classifier(
        config_path=args.config,
        use_llm=args.use_llm,
        deep_scan=args.deep_scan,
        base_url=args.base_url,
        model=args.model,
    )
    mover = Mover(
        output_dir=args.destination,
        use_symlinks=not args.move,
        skip_duplicates=args.skip_duplicates,
    )

    if args.use_llm or args.deep_scan:
        console.print(f"LLM Backend: {classifier.base_url} (model: {classifier.model})")
    print("-" * 50)

    # 1. Scan phase
    console.print("[yellow]Scanning directories (safely avoiding system files)...[/yellow]")
    safe_files = list(scanner.scan(str(src)))
    console.print(f"Found {len(safe_files)} safe files to process.")

    if not safe_files:
        console.print("Nothing to do.")
        sys.exit(0)

    # 2. Classify and Move phase
    for file_path in track(safe_files, description="Processing files..."):
        file_hash = None
        if args.skip_duplicates:
            try:
                file_hash, duplicate_of = mover.find_duplicate(file_path)
            except Exception as e:
                mover.report["skipped_files"].append({
                    "source": str(file_path),
                    "error": str(e),
                })
                continue
            if duplicate_of is not None:
                mover.report["skipped_files"].append({
                    "source": str(file_path),
                    "reason": f"duplicate of {duplicate_of}",
                })
                continue

        category = classifier.classify(file_path)
        mover.move_file(file_path, category, dry_run=args.dry_run, _file_hash=file_hash)

    # 3. Report phase
    mover.save_report(dry_run=args.dry_run)

    console.print("\n[bold green]Processing Complete![/bold green]")
    if args.dry_run:
        console.print("[dim]This was a dry run. No files were actually moved/linked.[/dim]")
    else:
        console.print(f"Saved cleaning report to {mover.report_file}")
        console.print(f"Saved transaction log to {mover.transaction_log}")

    for cat, count in mover.report["summary"].items():
        console.print(f"  - {cat}: {count} files")

    if mover.report["skipped_files"]:
        dup_count = sum(1 for item in mover.report["skipped_files"] if "reason" in item)
        err_count = len(mover.report["skipped_files"]) - dup_count
        if err_count and dup_count:
            console.print(
                f"[yellow]Skipped {len(mover.report['skipped_files'])} files "
                f"({dup_count} duplicates, {err_count} errors). See report for details.[/yellow]"
            )
        elif dup_count:
            console.print(
                f"[yellow]Skipped {dup_count} duplicate file(s). See report for details.[/yellow]"
            )
        else:
            console.print(
                f"[red]Skipped {err_count} files due to errors. See report for details.[/red]"
            )


if __name__ == "__main__":
    main()
