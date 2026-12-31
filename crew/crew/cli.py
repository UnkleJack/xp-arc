"""Commands: add a source, or check one again."""

import argparse
import sys
from pathlib import Path

from .db import open_db
from .prove import prove
from .report import summary, write_report
from .scan import ScanError, scan_source

HOME = Path.home() / ".xparc-crew"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m crew", description="List every file in a folder and prove none was missed.")
    commands = parser.add_subparsers(dest="command", required=True)
    add = commands.add_parser("add", help="scan a folder (safe to run again)")
    add.add_argument("folder", type=Path)
    add.add_argument("--name", required=True, help='what to call it, such as "Zo export"')
    add.add_argument("--kind", required=True, choices=("zo", "computer", "hermes", "google"))
    check = commands.add_parser("report", help="check a scanned folder again and rewrite its report")
    check.add_argument("name")
    for command in (add, check):
        command.add_argument("--home", type=Path, default=HOME, help="where the app keeps its own files")
    args = parser.parse_args(argv)
    home = args.home.expanduser().resolve()
    try:
        return _add(args, home) if args.command == "add" else _report(args.name, home)
    except ScanError as error:
        print(error, file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("\nStopped. Run the same command again and it will continue.", file=sys.stderr)
        return 130


def _add(args: argparse.Namespace, home: Path) -> int:
    folder = args.folder.expanduser().resolve()
    if not folder.is_dir():
        raise ScanError(f"{folder} isn't a folder.")
    if home.is_relative_to(folder):
        raise ScanError(f"The app's own folder ({home}) is inside {folder}. Pick a smaller folder, or use --home.")
    if folder.is_relative_to(home):
        raise ScanError(f"{folder} is inside the app's own folder ({home}).")
    con = open_db(home)
    try:
        source_id = scan_source(
            con, args.name, args.kind, folder, home, lambda count: print(f"  {count:,} so far", flush=True)
        )
        return _finish(con, source_id, home)
    finally:
        con.close()


def _report(name: str, home: Path) -> int:
    if not (home / "crew.db").exists():
        raise ScanError("Nothing has been scanned yet.")
    con = open_db(home)
    try:
        row = con.execute("SELECT id FROM source WHERE name = ?", (name,)).fetchone()
        if row is None:
            names = ", ".join(r["name"] for r in con.execute("SELECT name FROM source ORDER BY name"))
            raise ScanError(f'Nothing is called "{name}". Scanned so far: {names or "nothing"}.')
        return _finish(con, row["id"], home)
    finally:
        con.close()


def _finish(con, source_id: int, home: Path) -> int:
    proof = prove(con, source_id, home)
    print(summary(con, source_id, proof))
    print(f"\nFull report: {write_report(con, source_id, home, proof)}")
    return 0 if proof.balanced else 1
