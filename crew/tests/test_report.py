import csv

from crew import scan
from crew.prove import prove
from crew.report import summary, write_report
from crew.scan import scan_source


def report(con, src, home):
    source_id = scan_source(con, "Zo", "zo", src, home)
    proof = prove(con, source_id, home)
    return write_report(con, source_id, home, proof), summary(con, source_id, proof)


def test_report_says_what_happened(con, src, home):
    (src / "a").write_text("same")
    (src / "b").write_text("same")
    (src / "bad.zip").write_text("no")
    (src / "venv").mkdir()
    (src / "venv" / "x").write_text("x")
    page, text = report(con, src, home)
    html = page.read_text()
    assert text.startswith("Every file is counted, but 1 couldn't be read or unpacked.\nThis covers what is in the folder. "
                           "It can't know what the old service left out.")
    for part in ("4 files found", "2 listed", "1 skipped by rule", "1 couldn't be read or unpacked",
                 "1 is an exact copy of another file"):
        assert part in text
    assert "bad.zip" in html and "damaged" in html
    assert "downloaded code library" in html


def test_unbalanced_report_leads_with_the_problem(con, src, home):
    (src / "a").write_text("a")
    source_id = scan_source(con, "Zo", "zo", src, home)
    (src / "late").write_text("x")
    proof = prove(con, source_id, home)
    assert summary(con, source_id, proof).startswith("1 file is not accounted for.")
    assert "late" in write_report(con, source_id, home, proof).read_text()


def test_names_are_shown_as_text(con, src, home):
    (src / "<script>x.zip").write_text("no")
    page, _ = report(con, src, home)
    assert "<script>" not in page.read_text()
    assert "&lt;script&gt;" in page.read_text()


def test_csv_cells_cannot_run_as_formulas(con, src, home):
    for name in ("=1+1", "+a", "-b", "@c", "plain"):
        (src / name).write_text("x")
    page, _ = report(con, src, home)
    with open(page.with_name("files.csv"), newline="", encoding="utf-8") as file:
        paths = {row["path"] for row in csv.DictReader(file)}
    assert paths == {"'=1+1", "'+a", "'-b", "'@c", "plain"}


def test_headline_is_only_all_clear_when_everything_was_read(con, src, home):
    (src / "a").write_text("a")
    _, text = report(con, src, home)
    assert text.startswith("Every file is accounted for.")
    assert "Download Now" not in text


def test_icloud_files_come_with_the_fix(con, src, home, monkeypatch):
    (src / "a").write_text("a")
    monkeypatch.setattr(scan, "is_in_icloud_only", lambda st: True)
    page, text = report(con, src, home)
    assert text.startswith("Every file is counted, but 1 couldn't be read or unpacked.")
    for place in (text, page.read_text()):
        assert "1 file is only in iCloud" in place and "Download Now" in place
