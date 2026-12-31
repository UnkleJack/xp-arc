import pytest

from crew import cli


def add(folder, home, name="Zo"):
    return cli.main(["add", str(folder), "--name", name, "--kind", "zo", "--home", str(home)])


def test_add_then_report(src, home, capsys):
    (src / "a").write_text("a")
    assert add(src, home) == 0
    assert "Every file is accounted for." in capsys.readouterr().out
    (src / "late").write_text("x")
    assert cli.main(["report", "zo", "--home", str(home)]) == 2
    assert "Zo" in capsys.readouterr().err
    assert cli.main(["report", "Zo", "--home", str(home)]) == 1
    assert "1 file is not accounted for." in capsys.readouterr().out


def test_missing_folder(tmp_path, home, capsys):
    assert add(tmp_path / "nope", home) == 2
    assert "isn't a folder" in capsys.readouterr().err
    assert not home.exists()


@pytest.mark.parametrize("inside", ["home", "source"])
def test_overlapping_folders_are_refused_before_writing(tmp_path, capsys, inside):
    outer = tmp_path / "outer"
    inner = outer / "inner"
    inner.mkdir(parents=True)
    source, home = (outer, inner / "app") if inside == "home" else (inner, outer)
    before = sorted(tmp_path.rglob("*"))
    assert add(source, home) == 2
    assert "inside" in capsys.readouterr().err
    assert sorted(tmp_path.rglob("*")) == before


def test_ctrl_c_says_how_to_continue(src, home, capsys, monkeypatch):
    def stop(*args, **kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "scan_source", stop)
    assert add(src, home) == 130
    assert "same command again" in capsys.readouterr().err
