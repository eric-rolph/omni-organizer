import argparse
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
    parser.add_argument("source", help="Source directory or drive to scan")
    parser.add_argument("destination", help="Destination directory for organized files")
    parser.add_argument("--dry-run", action="store_true", help="Print what would happen without modifying anything")
    parser.add_argument("--use-llm", action="store_true", help="Use Ornith LLM for ambiguous files (Requires LM Studio)")
    parser.add_argument("--deep-scan", action="store_true", help="Extract text/images/metadata to semantic sort (Implies --use-llm)")
    parser.add_argument("--move", action="store_true", help="Physically move files instead of Symlinking (DANGEROUS)")
    
    args = parser.parse_args(argv)
    
    src = Path(args.source)
    if not src.exists():
        console.print(f"[red]Error: Source path '{src}' does not exist.[/red]")
        sys.exit(1)
        
    console.print(f"[bold cyan]Omni-Organizer starting...[/bold cyan]")
    console.print(f"Source: {src}")
    console.print(f"Destination: {args.destination}")
    console.print(f"Mode: {'DRY RUN' if args.dry_run else ('MOVE' if args.move else 'SYMLINK')}")
    console.print(f"LLM Enabled: {args.use_llm or args.deep_scan}")
    console.print(f"Deep Scan: {args.deep_scan}")
    print("-" * 50)
    
    scanner = Scanner()
    classifier = Classifier(use_llm=args.use_llm, deep_scan=args.deep_scan)
    mover = Mover(output_dir=args.destination, use_symlinks=not args.move)
    
    # 1. Scan phase
    console.print("[yellow]Scanning directories (safely avoiding system files)...[/yellow]")
    safe_files = list(scanner.scan(str(src)))
    console.print(f"Found {len(safe_files)} safe files to process.")
    
    if not safe_files:
        console.print("Nothing to do.")
        sys.exit(0)
        
    # 2. Classify and Move phase
    for file_path in track(safe_files, description="Processing files..."):
        category = classifier.classify(file_path)
        mover.move_file(file_path, category, dry_run=args.dry_run)
        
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
        console.print(f"[red]Skipped {len(mover.report['skipped_files'])} files due to errors. See report for details.[/red]")

if __name__ == "__main__":
    main()
