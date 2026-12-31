"""Count the source again, with separate walking code, and compare path by path."""

import os
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

from .archives import DAMAGED, count_members, is_archive, unpacked_folder
from .scan import as_text


@dataclass
class Proof:
    on_disk: int = 0
    listed: int = 0
    skipped: int = 0
    failed: int = 0
    in_archives: int = 0
    missing: list[str] = field(default_factory=list)
    extra: list[str] = field(default_factory=list)
    unopened: list[str] = field(default_factory=list)

    @property
    def problems(self) -> int:
        return len(self.missing) + len(self.extra) + len(self.unopened)

    @property
    def balanced(self) -> bool:
        return not self.problems and self.on_disk == self.listed + self.skipped + self.failed


def prove(con: sqlite3.Connection, source_id: int, home: Path) -> Proof:
    root = con.execute("SELECT root FROM source WHERE id = ?", (source_id,)).fetchone()["root"]
    rows: dict[str, dict[str, sqlite3.Row]] = {}
    for row in con.execute("SELECT * FROM file WHERE source_id = ? AND status != 'gone'", (source_id,)):
        rows.setdefault(row["container"], {})[row["path"]] = row
    proof = Proof()
    _compare(proof, rows, Path(root), "", home)
    return proof


def _compare(proof: Proof, rows: dict, folder: Path, container: str, home: Path) -> int:
    """Compare one folder (the source, or one unpacked archive). Returns how many files it holds."""
    listed = rows.get(container, {})
    groups = {path: 0 for path, row in listed.items() if row["kind"] == "group"}
    label = f"{container} > " if container else ""
    seen, archives, count = set(), [], 0

    def unopened(error: OSError) -> None:
        proof.unopened.append(label + as_text(os.path.relpath(error.filename, folder)))

    for here, folders, files in os.walk(folder, onerror=unopened):
        links = [name for name in folders if os.path.islink(os.path.join(here, name))]
        for name in files + links:
            count += 1
            real = os.path.join(here, name)
            path = as_text(os.path.relpath(real, folder))
            group = _group_holding(path, groups)
            if group is not None:
                groups[group] += 1
                if not container:
                    proof.skipped += 1
            elif path not in listed or path in seen:
                proof.missing.append(label + path)
            else:
                seen.add(path)
                row = listed[path]
                if not container:
                    proof.failed += row["status"] == "failed"
                    proof.listed += row["status"] == "waiting"
                if row["kind"] == "file" and row["status"] == "waiting" and is_archive(Path(real)):
                    archives.append((Path(real), path, row["sha256"]))
    if container:
        proof.in_archives += count
    else:
        proof.on_disk = count

    for path, found in groups.items():
        if found != listed[path]["group_count"]:
            proof.missing.append(f"{label}{path} (listed as {listed[path]['group_count']} files, found {found})")
    proof.extra += [
        label + path for path, row in listed.items() if row["kind"] in ("file", "link") and path not in seen
    ]
    for archive, path, sha256 in archives:
        found = _compare(proof, rows, unpacked_folder(sha256, home), label + path, home)
        try:
            expected = count_members(archive)
        except (OSError, *DAMAGED):
            expected = None
        if found != expected:
            holds = "can no longer be read" if expected is None else f"holds {expected} files, found {found}"
            proof.missing.append(f"{label}{path} ({holds})")
    return count


def _group_holding(path: str, groups: dict[str, int]) -> str | None:
    """The skipped folder this path is in, if any."""
    parts = path.split("/")
    for end in range(1, len(parts)):
        if (parent := "/".join(parts[:end])) in groups:
            return parent
    return None
