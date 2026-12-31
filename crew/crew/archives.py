"""Unpack archives into the app's own folder, trusting nothing inside them.

Members are written one by one instead of with extractall(), so the size limit
holds while writing, links are never created, and no member can leave the folder.
"""

import errno
import lzma
import os
import shutil
import tarfile
import time
import zipfile
import zlib
from collections.abc import Iterator
from pathlib import Path
from typing import IO, NamedTuple

ENDINGS = (".zip", ".tar", ".tar.gz", ".tgz")
MAX_MEMBERS = 100_000
MAX_BYTES = 5 * 1024**3
MAX_DEPTH = 3
BLOCK = 1024 * 1024

DAMAGED = (
    zipfile.BadZipFile, tarfile.TarError, zlib.error, lzma.LZMAError,
    EOFError, NotImplementedError, RuntimeError, ValueError, KeyError,
)


class ArchiveError(Exception):
    """The archive was not unpacked; the message says why in plain words."""


class Member(NamedTuple):
    name: str
    modified: float
    data: IO[bytes] | bytes


def is_archive(path: Path) -> bool:
    return path.name.lower().endswith(ENDINGS)


def unpacked_folder(sha256: str, home: Path) -> Path:
    return home / "unpacked" / sha256


def unpack(path: Path, sha256: str, home: Path) -> Path:
    target = unpacked_folder(sha256, home)
    if target.is_dir():
        return target
    partial = target.with_name(sha256 + ".partial")
    shutil.rmtree(partial, ignore_errors=True)
    partial.mkdir(parents=True)
    try:
        _write_members(path, partial)
        partial.rename(target)
    except ArchiveError:
        raise
    except DAMAGED as error:
        raise ArchiveError(f"damaged or not a real archive ({error})") from error
    except OSError as error:
        if error.errno == errno.ENOSPC:
            raise ArchiveError("not enough disk space to unpack it") from error
        raise ArchiveError(f"couldn't be unpacked ({error.strerror or error})") from error
    finally:
        shutil.rmtree(partial, ignore_errors=True)
    return target


def _write_members(path: Path, folder: Path) -> None:
    room = MAX_BYTES
    members = _zip_members(path) if path.name.lower().endswith(".zip") else _tar_members(path)
    for count, member in enumerate(members, start=1):
        if count > MAX_MEMBERS:
            raise ArchiveError(f"holds too many files (more than {MAX_MEMBERS:,})")
        destination = _free_name(folder / _safe_name(member.name))
        destination.parent.mkdir(parents=True, exist_ok=True)
        with open(destination, "xb") as out:
            if isinstance(member.data, bytes):
                out.write(member.data)
            else:
                with member.data as data:
                    while block := data.read(BLOCK):
                        room -= len(block)
                        if room < 0:
                            raise ArchiveError(f"too large once unpacked (more than {MAX_BYTES:,} bytes)")
                        out.write(block)
        os.utime(destination, (member.modified, member.modified))


def _safe_name(name: str) -> str:
    parts = [part for part in name.split("/") if part not in ("", ".")]
    if name.startswith("/") or ".." in parts or "\0" in name or not parts:
        raise ArchiveError("has a file that tries to land outside its folder")
    return "/".join(parts)


def _free_name(path: Path) -> Path:
    """Keep every member, even when two share a name (or differ only by case on a Mac)."""
    candidate, number = path, 1
    while os.path.lexists(candidate):
        number += 1
        candidate = path.with_name(f"{path.name} (copy {number})")
    return candidate


def _zip_members(path: Path) -> Iterator[Member]:
    with zipfile.ZipFile(path) as archive:
        for info in archive.infolist():
            if info.is_dir():
                continue
            if info.flag_bits & 1:
                raise ArchiveError("protected by a password")
            try:
                modified = time.mktime((*info.date_time, 0, 0, -1))
            except (ValueError, OverflowError):
                modified = 0
            yield Member(info.filename, modified, archive.open(info))


def _tar_members(path: Path) -> Iterator[Member]:
    with tarfile.open(path, "r:*") as archive:
        for info in archive:
            if info.isdir():
                continue
            if info.isreg() or info.islnk():
                yield Member(info.name, info.mtime, archive.extractfile(info))
            else:
                what = f"link to {info.linkname}" if info.issym() else "special file"
                yield Member(info.name, info.mtime, what.encode("utf-8", "backslashreplace"))


def count_members(path: Path) -> int:
    """How many files the archive says it holds, read from its own list."""
    if path.name.lower().endswith(".zip"):
        with zipfile.ZipFile(path) as archive:
            return sum(not info.is_dir() for info in archive.infolist())
    with tarfile.open(path, "r:*") as archive:
        return sum(not info.isdir() for info in archive)
