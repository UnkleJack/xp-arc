"""The report: a short summary, a page for the browser, and the full list as a spreadsheet file."""

import csv
import sqlite3
from html import escape
from pathlib import Path

from .prove import Proof
from .scan import NOT_DOWNLOADED

SHOWN = 500  # rows per table on the page; files.csv always has everything
LIMIT_NOTE = "This covers what is in the folder. It can't know what the old service left out."
COLUMNS = ("container", "path", "kind", "size", "modified_ns", "sha256", "status", "reason", "group_count")


def _count(number: int, one: str, many: str) -> str:
    return f"{number:,} {one if number == 1 else many}"


def _headline(proof: Proof) -> str:
    if proof.balanced and proof.failed:
        return f"Every file is counted, but {proof.failed:,} couldn't be read or unpacked."
    if proof.balanced:
        return "Every file is accounted for."
    if proof.problems:
        return _count(proof.problems, "file is", "files are") + " not accounted for."
    return "The totals don't match, so this list can't be trusted yet."


def _facts(con: sqlite3.Connection, source_id: int, proof: Proof) -> list[str]:
    copies = con.execute(
        "SELECT count(*) - count(DISTINCT sha256) FROM file"
        " WHERE source_id = ? AND status = 'waiting' AND kind = 'file' AND size > 0",
        (source_id,),
    ).fetchone()[0]
    return [
        _count(proof.on_disk, "file found", "files found"),
        f"{proof.listed:,} listed",
        f"{proof.skipped:,} skipped by rule",
        f"{proof.failed:,} couldn't be read or unpacked",
        _count(proof.in_archives, "more file inside archives", "more files inside archives"),
        _count(copies, "is an exact copy of another file", "are exact copies of another file"),
    ]


def _icloud_tip(con: sqlite3.Connection, source_id: int) -> str:
    waiting = con.execute(
        "SELECT count(*) FROM file WHERE source_id = ? AND status = 'failed' AND reason = ?",
        (source_id, NOT_DOWNLOADED),
    ).fetchone()[0]
    if not waiting:
        return ""
    return (
        _count(waiting, "file is", "files are") + " only in iCloud. In Finder, right-click the folder,"
        " choose Download Now, wait for it to finish, then run the same command again."
    )


def summary(con: sqlite3.Connection, source_id: int, proof: Proof) -> str:
    lines = [_headline(proof), LIMIT_NOTE, ""]
    lines += [f"  {fact}" for fact in _facts(con, source_id, proof)]
    if tip := _icloud_tip(con, source_id):
        lines += ["", tip]
    return "\n".join(lines)


def write_report(con: sqlite3.Connection, source_id: int, home: Path, proof: Proof) -> Path:
    folder = home / "reports" / str(source_id)
    folder.mkdir(parents=True, exist_ok=True)
    _write_csv(con, source_id, folder / "files.csv")
    page = folder / "report.html"
    page.write_text(_html(con, source_id, proof), encoding="utf-8")
    return page


def _write_csv(con: sqlite3.Connection, source_id: int, path: Path) -> None:
    with open(path, "w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file)
        writer.writerow(COLUMNS)
        for row in con.execute(
            f"SELECT {', '.join(COLUMNS)} FROM file WHERE source_id = ? ORDER BY container, path", (source_id,)
        ):
            writer.writerow([_safe_cell(value) for value in row])


def _safe_cell(value: object) -> object:
    """Stop a spreadsheet from running a file name as a formula."""
    return "'" + value if isinstance(value, str) and value.startswith(("=", "+", "-", "@")) else value


def _html(con: sqlite3.Connection, source_id: int, proof: Proof) -> str:
    source = con.execute("SELECT * FROM source WHERE id = ?", (source_id,)).fetchone()

    def rows(where: str) -> list[tuple[str, str]]:
        return [
            ((f"{row['container']} > " if row["container"] else "") + row["path"], row["reason"]
             + (f", {row['group_count']:,} files" if row["kind"] == "group" else ""))
            for row in con.execute(
                f"SELECT * FROM file WHERE source_id = ? AND {where} ORDER BY container, path", (source_id,)
            )
        ]

    problems = [(path, "on disk but not in the list") for path in proof.missing]
    problems += [(path, "in the list but not on disk") for path in proof.extra]
    problems += [(path, "folder that couldn't be opened") for path in proof.unopened]
    facts = "".join(f"<li>{escape(fact)}</li>" for fact in _facts(con, source_id, proof))
    return f"""<!doctype html>
<html lang="en"><meta charset="utf-8"><title>{escape(source['name'])}: file report</title>
<style>
:root {{ color-scheme: light dark; }}
body {{ font: 16px/1.5 system-ui, sans-serif; max-width: 60rem; margin: 2rem auto; padding: 0 1rem; }}
table {{ border-collapse: collapse; width: 100%; }}
td, th {{ text-align: left; padding: .4rem .6rem; border-bottom: 1px solid #8886; overflow-wrap: anywhere; }}
</style>
<h1>{escape(_headline(proof))}</h1>
<p>{escape(LIMIT_NOTE)}</p>
<p>{escape(source['name'])}, from {escape(source['root'])}. Last read {escape(source['read_at'] or 'never')} (UTC).</p>
<ul>{facts}</ul>
<p>{escape(_icloud_tip(con, source_id))}</p>
{_table("Not accounted for", problems)}
{_table("Couldn't be read or unpacked", rows("status = 'failed'"))}
{_table("Skipped by rule", rows("status = 'skipped'"))}
<p>Every file is listed in files.csv, next to this page.</p>
</html>
"""


def _table(title: str, rows: list[tuple[str, str]]) -> str:
    if not rows:
        return ""
    body = "".join(f"<tr><td>{escape(path)}</td><td>{escape(why)}</td></tr>" for path, why in rows[:SHOWN])
    more = f"<p>Showing {SHOWN:,} of {len(rows):,}.</p>" if len(rows) > SHOWN else ""
    return f"<h2>{escape(title)}</h2><table><tr><th>Where</th><th>Why</th></tr>{body}</table>{more}"
