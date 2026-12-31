import os
import zipfile

import pytest

from crew import scan
from crew.scan import ScanError, scan_source


def run(con, src, home):
    return scan_source(con, "Zo", "zo", src, home)


def test_second_scan_adds_nothing_and_does_not_reread(con, src, home, rows, monkeypatch):
    (src / "a").write_text("a")
    with zipfile.ZipFile(src / "z.zip", "w") as z:
        z.writestr("m", "m")
    run(con, src, home)
    before = {key: tuple(row) for key, row in rows().items()}
    monkeypatch.setattr(scan, "fingerprint", lambda path: pytest.fail("re-read"))
    run(con, src, home)
    assert {key: tuple(row) for key, row in rows().items()} == before


def test_changed_removed_and_returning_files(con, src, home, rows):
    (src / "a").write_text("a")
    (src / "b").write_text("b")
    run(con, src, home)
    old = rows()[("", "a")]
    (src / "a").write_text("changed")
    (src / "b").unlink()
    run(con, src, home)
    assert rows()[("", "a")]["id"] == old["id"]
    assert rows()[("", "a")]["sha256"] != old["sha256"]
    assert rows()[("", "b")]["status"] == "gone"
    (src / "b").write_text("b")
    run(con, src, home)
    assert rows()[("", "b")]["status"] == "waiting"


def test_replaced_archive_retires_its_old_members(con, src, home, rows):
    for member in ("old", "new"):
        with zipfile.ZipFile(src / "z.zip", "w") as z:
            z.writestr(member, member * 3)
        run(con, src, home)
    assert rows()[("z.zip", "old")]["status"] == "gone"
    assert rows()[("z.zip", "new")]["status"] == "waiting"


def test_interrupted_scan_can_be_finished(con, src, home, rows, monkeypatch):
    for i in range(10):
        (src / f"{i}").write_text(str(i))
    real = scan.fingerprint

    def stop(path):
        if path.name == "6":
            raise KeyboardInterrupt
        return real(path)

    monkeypatch.setattr(scan, "COMMIT_EVERY", 2)
    monkeypatch.setattr(scan, "fingerprint", stop)
    with pytest.raises(KeyboardInterrupt):
        run(con, src, home)
    assert 0 < len(rows()) < 10
    monkeypatch.setattr(scan, "fingerprint", real)
    run(con, src, home)
    assert len(rows()) == 10
    assert all(r["status"] == "waiting" and r["sha256"] for r in rows().values())


def test_interruption_never_marks_files_gone(con, src, home, rows, monkeypatch):
    for name in "abc":
        (src / name).write_text(name)
    run(con, src, home)
    (src / "a").write_text("changed")

    def stop(path):
        raise KeyboardInterrupt

    monkeypatch.setattr(scan, "fingerprint", stop)
    with pytest.raises(KeyboardInterrupt):
        run(con, src, home)
    assert not [r for r in rows().values() if r["status"] == "gone"]


def test_name_or_folder_reuse_is_refused(con, src, home, tmp_path):
    run(con, src, home)
    other = tmp_path / "other"
    other.mkdir()
    with pytest.raises(ScanError, match="already used"):
        scan_source(con, "Zo", "zo", other, home)
    with pytest.raises(ScanError, match="already added"):
        scan_source(con, "Again", "zo", src, home)


def test_files_in_a_folder_that_is_locked_later_are_not_gone(con, src, home, rows, monkeypatch):
    (src / "sub").mkdir()
    (src / "sub" / "a").write_text("a")
    run(con, src, home)
    real = os.scandir

    def deny(path):
        if os.path.basename(path) == "sub":
            raise PermissionError(13, "Permission denied")
        return real(path)

    monkeypatch.setattr(scan.os, "scandir", deny)
    run(con, src, home)
    assert rows()[("", "sub/a")]["status"] == "waiting"
