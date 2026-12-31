import os
import zipfile

import pytest

from crew.archives import unpacked_folder
from crew.prove import prove
from crew.scan import scan_source


@pytest.fixture
def scanned(con, src, home):
    (src / "sub").mkdir()
    (src / "sub" / "a").write_text("a")
    (src / "b").write_text("b")
    (src / "link").symlink_to("b")
    (src / "node_modules").mkdir()
    (src / "node_modules" / "x.js").write_text("x")
    (src / "node_modules" / "y.js").write_text("y")
    (src / "bad.zip").write_text("no")
    with zipfile.ZipFile(src / "z.zip", "w") as z:
        z.writestr("m1", "1")
        z.writestr("d/m2", "2")
    return scan_source(con, "Zo", "zo", src, home)


def test_clean_scan_balances(con, home, scanned):
    proof = prove(con, scanned, home)
    assert (proof.on_disk, proof.listed, proof.skipped, proof.failed) == (7, 4, 2, 1)
    assert proof.in_archives == 2
    assert (proof.missing, proof.extra, proof.unopened) == ([], [], [])
    assert proof.balanced


def test_lost_row_is_named(con, home, scanned):
    con.execute("DELETE FROM file WHERE path = 'sub/a'")
    proof = prove(con, scanned, home)
    assert proof.missing == ["sub/a"]
    assert not proof.balanced


def test_file_added_after_the_scan_is_named(con, src, home, scanned):
    (src / "late").write_text("x")
    assert prove(con, scanned, home).missing == ["late"]


def test_swapped_path_fails_even_though_totals_match(con, home, scanned):
    con.execute("UPDATE file SET path = 'other' WHERE path = 'b'")
    proof = prove(con, scanned, home)
    assert (proof.missing, proof.extra) == (["b"], ["other"])
    assert not proof.balanced


def test_group_with_the_wrong_count_is_named(con, src, home, scanned):
    (src / "node_modules" / "z.js").write_text("z")
    assert "node_modules" in prove(con, scanned, home).missing[0]


def test_lost_archive_member_is_named(con, home, scanned):
    con.execute("DELETE FROM file WHERE path = 'm1'")
    assert prove(con, scanned, home).missing == ["z.zip > m1"]


def test_archive_is_checked_against_its_own_list(con, home, scanned):
    """A member lost while unpacking, so neither the folder nor the database has it."""
    sha = con.execute("SELECT sha256 FROM file WHERE path = 'z.zip'").fetchone()[0]
    (unpacked_folder(sha, home) / "m1").unlink()
    con.execute("DELETE FROM file WHERE path = 'm1'")
    proof = prove(con, scanned, home)
    assert not proof.balanced
    assert "z.zip" in proof.missing[0]


def test_folder_that_cannot_be_opened_breaks_the_balance(con, src, home, scanned, monkeypatch):
    real = os.scandir

    def deny(path):
        if not isinstance(path, int) and os.path.basename(path) == "sub":
            raise PermissionError(13, "Permission denied", str(path))
        return real(path)

    monkeypatch.setattr(os, "scandir", deny)
    scan_source(con, "Zo", "zo", src, home)
    proof = prove(con, scanned, home)
    assert proof.unopened == ["sub"]
    assert not proof.balanced
