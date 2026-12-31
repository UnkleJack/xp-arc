import hashlib
import os
import sys

import pytest

from crew import scan
from crew.scan import ScanError, scan_source


def run(con, src, home):
    return scan_source(con, "Zo", "zo", src, home)


def test_lists_files_with_size_date_and_fingerprint(con, src, home, rows):
    (src / "a" / "b").mkdir(parents=True)
    (src / "one.txt").write_bytes(b"one")
    (src / "a" / "two.txt").write_bytes(b"two!")
    (src / "a" / "b" / "empty").write_bytes(b"")
    (src / ".env").write_bytes(b"hidden")
    os.utime(src / "one.txt", ns=(1_000_000_000, 5_000_000_000))
    run(con, src, home)
    assert {path for _, path in rows()} == {"one.txt", "a/two.txt", "a/b/empty", ".env"}
    one = rows()[("", "one.txt")]
    assert (one["status"], one["kind"], one["size"]) == ("waiting", "file", 3)
    assert one["modified_ns"] == 5_000_000_000
    assert one["sha256"] == hashlib.sha256(b"one").hexdigest()


def test_library_folder_becomes_one_skipped_row(con, src, home, rows):
    deep = src / "app" / "node_modules" / "x"
    deep.mkdir(parents=True)
    for i in range(5):
        (deep / f"{i}.js").write_bytes(b"12")
    run(con, src, home)
    assert list(rows()) == [("", "app/node_modules")]
    row = rows()[("", "app/node_modules")]
    assert (row["kind"], row["status"], row["group_count"], row["size"]) == ("group", "skipped", 5, 10)
    assert row["reason"]


def test_git_history_under_another_name_is_skipped(con, src, home, rows):
    git = src / ".git.OFF"
    (git / "objects").mkdir(parents=True)
    (git / "refs").mkdir()
    (git / "HEAD").write_text("ref")
    (git / "objects" / "o1").write_text("x")
    run(con, src, home)
    assert rows()[("", ".git.OFF")]["group_count"] == 2


def test_links_are_listed_and_never_followed(con, src, home, rows):
    (src / "sub").mkdir()
    (src / "sub" / "up").symlink_to(src)
    (src / "dead").symlink_to("nowhere")
    run(con, src, home)
    assert {(p, r["kind"]) for (_, p), r in rows().items()} == {("sub/up", "link"), ("dead", "link")}
    assert rows()[("", "dead")]["reason"] == "link to nowhere"


def test_unreadable_file_is_failed_and_scan_continues(con, src, home, rows, monkeypatch):
    (src / "a").write_text("a")
    (src / "b").write_text("b")
    real = scan.fingerprint

    def deny(path):
        if path.name == "a":
            raise PermissionError(13, "Permission denied")
        return real(path)

    monkeypatch.setattr(scan, "fingerprint", deny)
    run(con, src, home)
    assert rows()[("", "a")]["status"] == "failed"
    assert "Permission denied" in rows()[("", "a")]["reason"]
    assert rows()[("", "b")]["status"] == "waiting"


def test_folder_that_cannot_be_opened_is_recorded(con, src, home, rows, monkeypatch):
    (src / "locked").mkdir()
    (src / "ok").write_text("x")
    real = os.scandir

    def deny(path):
        if os.path.basename(path) == "locked":
            raise PermissionError(13, "Permission denied")
        return real(path)

    monkeypatch.setattr(scan.os, "scandir", deny)
    run(con, src, home)
    assert (rows()[("", "locked")]["kind"], rows()[("", "locked")]["status"]) == ("folder", "failed")
    assert rows()[("", "ok")]["status"] == "waiting"


def test_icloud_file_is_never_opened(con, src, home, rows, monkeypatch):
    (src / "cloud").write_text("x")
    monkeypatch.setattr(scan, "is_in_icloud_only", lambda st: True)
    monkeypatch.setattr(scan, "fingerprint", lambda path: pytest.fail("opened"))
    run(con, src, home)
    assert rows()[("", "cloud")]["reason"] == "not downloaded from iCloud"


def test_icloud_flag():
    class Stat:
        st_flags = 0x40000020

    assert scan.is_in_icloud_only(Stat())
    assert not scan.is_in_icloud_only(object())


def test_file_that_disappears(con, src, home, rows, monkeypatch):
    (src / "a").write_text("a")

    def vanish(path):
        raise FileNotFoundError(2, "gone")

    monkeypatch.setattr(scan, "fingerprint", vanish)
    run(con, src, home)
    assert rows()[("", "a")]["reason"] == "disappeared during the scan"


def test_file_that_changes_while_being_read(con, src, home, rows, monkeypatch):
    (src / "a").write_text("a")
    real = scan.fingerprint

    def grow(path):
        digest = real(path)
        path.write_text("longer")
        return digest

    monkeypatch.setattr(scan, "fingerprint", grow)
    run(con, src, home)
    assert rows()[("", "a")]["reason"] == "changed during the scan"


def test_awkward_names(con, src, home, rows):
    names = ["🐉.txt", "two\nlines"]
    if sys.platform != "darwin":  # macOS refuses names that aren't valid text
        names.append(os.fsdecode(b"bad\xff"))
    for name in names:
        (src / name).write_text("x")
    run(con, src, home)
    found = {path for _, path in rows()}
    assert {"🐉.txt", "two\nlines"} <= found
    assert len(found) == len(names)
    if sys.platform != "darwin":
        assert "bad\\xff" in found


def test_originals_are_untouched(con, src, home):
    (src / "a").write_text("a")
    os.utime(src / "a", ns=(1, 2_000_000_000))
    before = [(p, p.stat().st_mtime_ns, p.stat().st_mode) for p in sorted(src.rglob("*"))]
    run(con, src, home)
    assert [(p, p.stat().st_mtime_ns, p.stat().st_mode) for p in sorted(src.rglob("*"))] == before
    assert (src / "a").read_text() == "a"


def test_source_that_cannot_be_opened_is_refused(con, src, home, monkeypatch):
    def deny(path):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(scan.os, "scandir", deny)
    with pytest.raises(ScanError):
        run(con, src, home)
