"""Walk a source and record every file. Only ever reads the source."""

import hashlib
import os
import sqlite3
import stat
from collections.abc import Callable
from pathlib import Path

from .archives import MAX_DEPTH, ArchiveError, is_archive, unpack
from .db import log, now
from .rules import skip_reason

BLOCK = 1024 * 1024
COMMIT_EVERY = 200
NOT_DOWNLOADED = "not downloaded from iCloud"
SF_DATALESS = 0x40000000  # macOS: the contents are only in iCloud


class ScanError(Exception):
    """The scan was refused; the message says why in plain words."""


def as_text(path: str) -> str:
    """A path as storable text, even when the name isn't valid text."""
    return os.fsencode(path).decode("utf-8", "backslashreplace")


def is_in_icloud_only(st: os.stat_result) -> bool:
    return bool(getattr(st, "st_flags", 0) & SF_DATALESS)


def fingerprint(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as file:
        while block := file.read(BLOCK):
            digest.update(block)
    return digest.hexdigest()


def scan_source(
    con: sqlite3.Connection,
    name: str,
    kind: str,
    root: Path,
    home: Path,
    progress: Callable[[int], None] = lambda count: None,
) -> int:
    root = root.resolve()
    try:
        os.scandir(root).close()
    except OSError as error:
        raise ScanError(f"Can't open {root}: {error.strerror}") from error
    source_id = _source(con, name, kind, as_text(str(root)))
    log(con, "scan started", name)
    con.commit()
    scan = _Scan(con, source_id, home, progress)
    scan.walk(root, container="", depth=0)
    scan.mark_gone()
    con.execute("UPDATE source SET read_at = ? WHERE id = ?", (now(), source_id))
    log(con, "scan finished", f"{name}: {len(scan.seen)} rows")
    con.commit()
    return source_id


def _source(con: sqlite3.Connection, name: str, kind: str, root: str) -> int:
    row = con.execute("SELECT * FROM source WHERE name = ?", (name,)).fetchone()
    if row and row["root"] != root:
        raise ScanError(f'The name "{name}" is already used for {row["root"]}. Pick another name.')
    if row:
        con.execute("UPDATE source SET kind = ? WHERE id = ?", (kind, row["id"]))
        return row["id"]
    row = con.execute("SELECT name FROM source WHERE root = ?", (root,)).fetchone()
    if row:
        raise ScanError(f'That folder is already added as "{row["name"]}". Use that name to scan it again.')
    return con.execute(
        "INSERT INTO source(name, kind, root) VALUES (?, ?, ?)", (name, kind, root)
    ).lastrowid


class _Scan:
    def __init__(self, con, source_id, home, progress):
        self.con, self.source_id, self.home, self.progress = con, source_id, home, progress
        self.seen: set[tuple[str, str]] = set()
        self.unopened: list[tuple[str, str]] = []
        self.known = {
            (row["container"], row["path"]): row
            for row in con.execute("SELECT * FROM file WHERE source_id = ?", (source_id,))
        }

    def walk(self, top: Path, container: str, depth: int) -> None:
        folders = [top]
        while folders:
            folder = folders.pop()
            try:
                with os.scandir(folder) as listing:
                    entries = sorted(listing, key=lambda entry: entry.name)
            except OSError as error:
                self.unopened.append((container, self.relative(folder, top) + "/"))
                self.record(container, self.relative(folder, top), "folder", "failed",
                            reason=f"couldn't be opened ({error.strerror})")
                continue
            for entry in entries:
                path = Path(entry.path)
                relative = self.relative(path, top)
                if entry.is_symlink():
                    self.link(path, container, relative)
                elif entry.is_dir(follow_symlinks=False):
                    if reason := skip_reason(path):
                        self.group(path, container, relative, reason)
                    else:
                        folders.append(path)
                else:
                    self.file(path, container, relative, depth)

    @staticmethod
    def relative(path: Path, top: Path) -> str:
        return as_text(os.path.relpath(path, top))

    def link(self, path: Path, container: str, relative: str) -> None:
        try:
            modified, target = path.lstat().st_mtime_ns, os.readlink(path)
        except OSError as error:
            self.record(container, relative, "link", "failed", reason=_why(error))
            return
        self.record(container, relative, "link", "waiting", modified_ns=modified,
                    reason=f"link to {as_text(target)}")

    def group(self, folder: Path, container: str, relative: str, reason: str) -> None:
        count = size = 0
        for here, folders, files in os.walk(folder):
            links = [name for name in folders if os.path.islink(os.path.join(here, name))]
            for name in files + links:
                count += 1
                try:
                    size += os.lstat(os.path.join(here, name)).st_size
                except OSError:
                    pass
        self.record(container, relative, "group", "skipped", size=size, reason=reason, group_count=count)

    def file(self, path: Path, container: str, relative: str, depth: int) -> None:
        size, modified = 0, None
        try:
            before = path.lstat()
            size, modified = before.st_size, before.st_mtime_ns
            if not stat.S_ISREG(before.st_mode):
                raise ScanError("not a regular file")
            if is_in_icloud_only(before):
                raise ScanError(NOT_DOWNLOADED)
            old = self.known.get((container, relative))
            if old and old["sha256"] and (old["size"], old["modified_ns"]) == (size, modified):
                sha256 = old["sha256"]
            else:
                sha256 = fingerprint(path)
                after = path.lstat()
                if (after.st_size, after.st_mtime_ns) != (size, modified):
                    raise ScanError("changed during the scan")
        except (OSError, ScanError) as error:
            self.record(container, relative, "file", "failed", size=size, modified_ns=modified, reason=_why(error))
            return
        inside, problem = None, ""
        if is_archive(path):
            try:
                if depth >= MAX_DEPTH:
                    raise ArchiveError(f"more than {MAX_DEPTH} archives inside each other")
                inside = unpack(path, sha256, self.home)
            except ArchiveError as error:
                problem = str(error)
        self.record(container, relative, "file", "failed" if problem else "waiting",
                    size=size, modified_ns=modified, sha256=sha256, reason=problem)
        if inside:
            self.walk(inside, f"{container} > {relative}" if container else relative, depth + 1)

    def record(self, container, path, kind, status, *, size=0, modified_ns=None,
               sha256=None, reason="", group_count=0) -> None:
        self.con.execute(
            """INSERT INTO file(source_id, container, path, kind, size, modified_ns, sha256, status, reason, group_count)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT (source_id, container, path) DO UPDATE SET
                 kind = excluded.kind, size = excluded.size, modified_ns = excluded.modified_ns,
                 sha256 = excluded.sha256, status = excluded.status, reason = excluded.reason,
                 group_count = excluded.group_count""",
            (self.source_id, container, path, kind, size, modified_ns, sha256, status, reason, group_count),
        )
        self.seen.add((container, path))
        if len(self.seen) % COMMIT_EVERY == 0:
            self.con.commit()
            self.progress(len(self.seen))

    def mark_gone(self) -> None:
        """Only called after a complete walk, so an interrupted scan can't lose files."""
        def hidden(key):
            return any(key[0] == container and key[1].startswith(folder) for container, folder in self.unopened)

        self.con.executemany(
            "UPDATE file SET status = 'gone' WHERE source_id = ? AND container = ? AND path = ?",
            [(self.source_id, *key) for key in self.known.keys() - self.seen if not hidden(key)],
        )


def _why(error: Exception) -> str:
    if isinstance(error, FileNotFoundError):
        return "disappeared during the scan"
    if isinstance(error, OSError):
        return f"couldn't be read ({error.strerror})"
    return str(error)
