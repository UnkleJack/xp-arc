import io
import tarfile
import zipfile

import pytest

from crew import archives
from crew.scan import scan_source


def make_zip(path, members):
    with zipfile.ZipFile(path, "w") as z:
        for name, data in members:
            z.writestr(zipfile.ZipInfo(name, (2026, 3, 4, 5, 6, 8)), data)


def run(con, src, home):
    return scan_source(con, "Zo", "zo", src, home)


def test_zip_and_tgz_members_are_listed(con, src, home, rows):
    make_zip(src / "a.zip", [("in/x.txt", "x"), ("in/", "")])
    with tarfile.open(src / "b.tgz", "w:gz") as t:
        info = tarfile.TarInfo("./y.txt")
        info.size = 1
        t.addfile(info, io.BytesIO(b"y"))
        link = tarfile.TarInfo("away")
        link.type, link.linkname = tarfile.SYMTYPE, "/etc/passwd"
        t.addfile(link)
    run(con, src, home)
    assert set(rows()) == {
        ("", "a.zip"), ("a.zip", "in/x.txt"), ("", "b.tgz"), ("b.tgz", "y.txt"), ("b.tgz", "away"),
    }
    assert all(r["status"] == "waiting" for r in rows().values())
    assert not any(p.is_symlink() for p in home.rglob("*"))


def test_member_keeps_its_date(con, src, home, rows):
    import time
    make_zip(src / "a.zip", [("x", "x")])
    run(con, src, home)
    seconds = rows()[("a.zip", "x")]["modified_ns"] / 1e9
    assert time.localtime(seconds)[:6] == (2026, 3, 4, 5, 6, 8)


def test_same_archive_twice_is_unpacked_once(con, src, home, rows, monkeypatch):
    make_zip(src / "a.zip", [("x", "x")])
    (src / "b.zip").write_bytes((src / "a.zip").read_bytes())
    run(con, src, home)
    assert ("a.zip", "x") in rows() and ("b.zip", "x") in rows()
    assert len(list((home / "unpacked").iterdir())) == 1


@pytest.mark.parametrize("name", ["../evil.txt", "/evil.txt", "a/../../evil.txt"])
def test_escaping_member_fails_and_writes_nothing_outside(con, src, home, rows, name):
    make_zip(src / "a.zip", [("good", "g"), (name, "bad")])
    run(con, src, home)
    assert list(rows()) == [("", "a.zip")]
    assert rows()[("", "a.zip")]["status"] == "failed"
    assert "outside" in rows()[("", "a.zip")]["reason"]
    assert not list(home.parent.rglob("evil.txt"))
    assert not list((home / "unpacked").iterdir())


def test_each_problem_has_its_own_reason(con, src, home, rows, monkeypatch):
    (src / "damaged.zip").write_bytes(b"PK not really")
    make_zip(src / "locked.zip", [("x", "x")])
    data = bytearray((src / "locked.zip").read_bytes())
    data[6] |= 1  # the encrypted flag, in the file header and the directory
    data[data.index(b"PK\x01\x02") + 8] |= 1
    (src / "locked.zip").write_bytes(data)
    make_zip(src / "big.zip", [("x", "x" * 50)])
    make_zip(src / "many.zip", [(str(i), "") for i in range(4)])
    monkeypatch.setattr(archives, "MAX_BYTES", 40)
    monkeypatch.setattr(archives, "MAX_MEMBERS", 3)
    run(con, src, home)
    assert all(r["status"] == "failed" for r in rows().values())
    reasons = {path: r["reason"] for (_, path), r in rows().items()}
    assert "damaged" in reasons["damaged.zip"]
    assert "password" in reasons["locked.zip"]
    assert "too large" in reasons["big.zip"]
    assert "too many files" in reasons["many.zip"]
    assert not list((home / "unpacked").iterdir())


def test_truncated_tgz_is_failed(con, src, home, rows):
    import random
    with tarfile.open(src / "a.tgz", "w:gz") as t:
        info = tarfile.TarInfo("x")
        info.size = 100_000
        t.addfile(info, io.BytesIO(random.Random(1).randbytes(100_000)))
    (src / "a.tgz").write_bytes((src / "a.tgz").read_bytes()[:50_000])
    run(con, src, home)
    assert "damaged" in rows()[("", "a.tgz")]["reason"]


def test_members_with_the_same_name_are_all_kept(con, src, home, rows):
    with pytest.warns(UserWarning):
        make_zip(src / "a.zip", [("x", "1"), ("x", "2")])
    run(con, src, home)
    assert {p for c, p in rows() if c} == {"x", "x (copy 2)"}


def test_archives_inside_archives(con, src, home, rows, tmp_path):
    inner = tmp_path / "work.zip"
    make_zip(inner, [("deepest", "x")])
    for level in (3, 2, 1):
        data = inner.read_bytes()
        make_zip(inner, [(f"l{level}.zip", data)])
    (src / "top.zip").write_bytes(inner.read_bytes())
    run(con, src, home)
    assert ("top.zip > l1.zip", "l2.zip") in rows()
    last = rows()[("top.zip > l1.zip > l2.zip", "l3.zip")]
    assert last["status"] == "failed" and "inside each other" in last["reason"]


def test_library_folder_inside_archive_is_a_group(con, src, home, rows):
    make_zip(src / "a.zip", [("node_modules/a.js", "1"), ("node_modules/b.js", "2")])
    run(con, src, home)
    assert rows()[("a.zip", "node_modules")]["group_count"] == 2
