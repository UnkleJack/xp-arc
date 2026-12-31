import sqlite3
import stat
from datetime import datetime, timedelta

import pytest

from crew.db import log, open_db


def add_source(con):
    con.execute("INSERT INTO source(name, kind, root) VALUES ('Zo', 'zo', '/x')")


def add_file(con, status="waiting", kind="file"):
    con.execute(
        "INSERT INTO file(source_id, container, path, kind, size, status) VALUES (1, '', 'a', ?, 1, ?)",
        (kind, status),
    )


def test_opening_twice_keeps_rows(home):
    first = open_db(home)
    add_source(first)
    first.commit()
    first.close()
    assert open_db(home).execute("SELECT count(*) FROM source").fetchone()[0] == 1


def test_home_is_private(home, con):
    assert stat.S_IMODE(home.stat().st_mode) == 0o700


def test_same_file_twice_is_rejected(con):
    add_source(con)
    add_file(con)
    with pytest.raises(sqlite3.IntegrityError):
        add_file(con)


@pytest.mark.parametrize("bad", [{"status": "maybe"}, {"kind": "thing"}])
def test_unknown_values_are_rejected(con, bad):
    add_source(con)
    with pytest.raises(sqlite3.IntegrityError):
        add_file(con, **bad)


def test_log_uses_utc(con):
    log(con, "scan", "started")
    row = con.execute("SELECT * FROM activity").fetchone()
    assert (row["action"], row["detail"]) == ("scan", "started")
    assert datetime.fromisoformat(row["at"]).utcoffset() == timedelta(0)
