import pytest

from crew.db import open_db


@pytest.fixture
def home(tmp_path):
    return tmp_path / "app"


@pytest.fixture
def con(home):
    connection = open_db(home)
    yield connection
    connection.close()


@pytest.fixture
def src(tmp_path):
    folder = tmp_path / "export"
    folder.mkdir()
    return folder


@pytest.fixture
def rows(con):
    """Every file row, keyed by (container, path)."""
    def read():
        return {(r["container"], r["path"]): r for r in con.execute("SELECT * FROM file")}
    return read
