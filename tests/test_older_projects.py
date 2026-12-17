"""#6538: a GameCube, Wii, PC or DS game's project folder from an older edition's home (upstream decompdecomp,
decomp.wtf: `~/Decomp`) opens here as a copy, with its matched C and closest attempts, never touching the original."""

import json
import sqlite3
from pathlib import Path

import pytest

from decompnet.app import older_projects, saves
from decompnet.app.engine import RomNetwork
from decompnet.network import NetworkError


def _snapshot(folder: Path) -> dict:
    return {p.relative_to(folder).as_posix(): (p.read_bytes() if p.is_file() else None) for p in folder.rglob("*")}


def _old_home(tmp_path: Path, *, database: bool = True) -> tuple[Path, Path]:
    """An older edition's home with a Wii game started from scratch, as its scratch import leaves it (synthetic)."""
    home = tmp_path / "Decomp"
    root = home / "wii-game"
    (root / "src" / "auto").mkdir(parents=True)
    (root / ".decomp.wtf.json").write_text(json.dumps({
        "created": "from scratch", "platform": "wii", "version": "RXXE01", "compiler": "GC/3.0a5",
        "game": {"what": "your copy of the game", "path": "orig/RXXE01/sys/main.dol", "sha1": "ab" * 20},
        "setup": [["python", "configure.py", "--dtk", "/old/tools/dtk"], ["ninja"]]}))
    (root / "src" / "auto" / "text_80004000.c").write_text("int matched(void) { return 1; }\n")
    (root / "orig" / "RXXE01").mkdir(parents=True)
    (root / "orig" / "RXXE01" / ".gitkeep").write_text("")
    (root / "build" / "RXXE01").mkdir(parents=True)
    (root / "build" / "RXXE01" / "main.o").write_bytes(b"\0object")
    (root / ".decomp-wtf").mkdir()
    (root / ".decomp-wtf" / "index.json").write_text("{}")
    (root / "progress" / "best").mkdir(parents=True)
    (root / "progress" / "best" / "near.c").write_text(
        "/* near: the closest attempt so far, 90.0% match, by someone; it belongs in src/auto/text_80004000.c */\n\n"
        "int near(void) { return 2; }\n")
    if database:
        (home / ".decomp").mkdir()
        db = sqlite3.connect(home / ".decomp" / "decomp.db")
        db.executescript("CREATE TABLE projects(id INTEGER PRIMARY KEY, slug TEXT, name TEXT, root TEXT, config TEXT);"
                         "CREATE TABLE functions(id INTEGER PRIMARY KEY, project_id INTEGER, name TEXT, n_insns INTEGER, "
                         "status TEXT, best_source TEXT, best_score INTEGER);")
        db.execute("INSERT INTO projects VALUES(7, 'wii-game', 'A Wii Game', ?, ?)", (str(root), json.dumps({
            "kind": "fork", "origin": "scratch", "platform": "wii", "version": "RXXE01", "compiler": "GC/3.0a5",
            "program_sha1": "cd" * 20, "progress_folder": str(root / "progress"), "ready": True,
            "folder_owner": {"home": str(home / ".decomp" / "decomp.db")}})))
        db.execute("INSERT INTO functions(project_id,name,n_insns,status,best_source,best_score) "
                   "VALUES(7,'near',10,'open','int near(void) { return 3; }',50)")
        db.commit()
        db.close()
    return home, root


@pytest.fixture
def net(tmp_path):
    home = tmp_path / "Decomp-RetroReversing"
    (home / ".decomp").mkdir(parents=True)
    return RomNetwork(home / ".decomp" / "decomp.db", home)


@pytest.fixture
def measured(net, monkeypatch):
    """The project's setup and first measure, without its tools: what a build of the copied sources reports."""
    calls = []

    def setup(slug, game, filename="", log=print, move=False):
        calls.append((slug, game))
        proj = net.project_row(slug)
        with net.project_store(proj["id"]).tx() as db:
            db.execute("INSERT INTO functions(project_id,name,size,n_insns,status,unit,matched_source) "
                       "VALUES(?,'matched',8,2,'matched','auto/text_80004000','int matched(void) { return 1; }')",
                       (proj["id"],))
            db.execute("INSERT INTO functions(project_id,name,size,n_insns,status,unit,best_score) "
                       "VALUES(?,'near',40,10,'open','auto/text_80004000',1000)", (proj["id"],))
        return {}

    monkeypatch.setattr(net.forks, "setup", setup)
    return calls


def test_a_wii_project_from_an_older_home_opens_as_a_copy_with_its_progress(net, measured, tmp_path):
    home, root = _old_home(tmp_path)
    before = _snapshot(home)
    game = tmp_path / "main.dol"
    game.write_bytes(b"synthetic")
    log = []
    out = saves.restore(net, str(root / "progress"), game, log=log.append)  # its progress folder: the project above
    assert out["matched"] == 1 and out["best"] == 1 and out["imported_from"] == str(root.resolve())
    assert measured == [(out["slug"], game)]
    proj = net.project_row(out["slug"])
    copy = Path(proj["root"])
    assert copy.parent == Path(net.workspace) and proj["name"] == "A Wii Game"
    assert (copy / "src" / "auto" / "text_80004000.c").read_text() == "int matched(void) { return 1; }\n"
    assert (copy / ".decomp.wtf.json").is_file() and (copy / "progress" / "best" / "near.c").is_file()
    assert not (copy / "build").exists()  # build output and the other home's state stay behind
    assert not (copy / ".decomp-wtf" / "index.json").exists()
    cfg = json.loads(proj["config"])
    assert (cfg["origin"], cfg["platform"], cfg["version"], cfg["compiler"]) == ("scratch", "wii", "RXXE01", "GC/3.0a5")
    assert cfg["program_sha1"] == "cd" * 20 and cfg["fork_kind"] == "manifest"
    assert "progress_folder" not in cfg and "folder_owner" not in cfg and not cfg.get("ready")  # the old home's own
    near = net.project_store(proj["id"]).one("SELECT best_source, best_score FROM functions WHERE name='near'")
    assert "return 3;" in near["best_source"] and near["best_score"] == 50  # the old database's, read only
    assert _snapshot(home) == before  # the original home is never written
    with pytest.raises(NetworkError, match="already open here"):
        saves.restore(net, str(root), game, log=log.append)


def test_without_its_home_the_saved_best_files_come_along_and_setup_waits_for_the_game(net, measured, tmp_path):
    _, root = _old_home(tmp_path, database=False)
    log = []
    out = saves.restore(net, str(root), None, log=log.append)
    assert measured == []  # no game in the copy and none chosen: the project page asks for it
    assert any("on the project page" in line for line in log)
    proj = net.project_row(out["slug"])
    cfg = json.loads(proj["config"])
    assert cfg["platform"] == "wii" and cfg["origin"] == "scratch" and cfg["imported_from"] == str(root.resolve())
    # (no function rows before setup: the attempts wait in the copied best/ files)
    assert (Path(proj["root"]) / "progress" / "best" / "near.c").is_file()
    assert older_projects._saved_attempts(root / "progress") == {"near": ("int near(void) { return 2; }\n", 90.0)}


def test_a_failed_setup_keeps_the_copy_and_says_how_to_finish(net, tmp_path, monkeypatch):
    _, root = _old_home(tmp_path)
    (root / "orig" / "RXXE01" / "sys").mkdir()
    (root / "orig" / "RXXE01" / "sys" / "main.dol").write_bytes(b"synthetic")

    def broken(*_args, **_kw):
        raise NetworkError("Install Metrowerks CodeWarrior in Setup.")

    monkeypatch.setattr(net.forks, "setup", broken)
    log = []
    out = saves.restore(net, str(root), None, log=log.append)
    assert out["matched"] == 0 and net.project_row(out["slug"])
    assert any("setup didn't finish" in line and "CodeWarrior" in line for line in log)


def test_a_folder_that_is_neither_a_save_nor_a_project_says_what_to_choose(net, tmp_path):
    (tmp_path / "random").mkdir()
    with pytest.raises(NetworkError, match=r"\.decomp\.wtf\.json") as error:
        saves.restore(net, str(tmp_path / "random"), None, log=lambda *_: None)
    assert "decompdecomp.json" in str(error.value)
    assert not (tmp_path / "random" / ".decomp-wtf").exists()  # looking never writes the chosen folder


def test_projects_are_recognised_only_by_what_decompdecomp_leaves_in_them(tmp_path):
    _, root = _old_home(tmp_path, database=False)
    assert older_projects.project_root(root) == root
    assert older_projects.project_root(root / "progress") == root
    public = tmp_path / "public"
    public.mkdir()
    (public / "objdiff.json").write_text("{}")
    assert older_projects.project_root(public) is None  # a public decomp's checkout is a fork, not a save
    (public / ".decomp-wtf").mkdir()
    assert older_projects.project_root(public) == public  # one an older edition forked


def test_other_homes_are_told_apart_from_this_one(net, tmp_path):
    home, root = _old_home(tmp_path)
    assert older_projects.other_home(root / "src", net) == home
    assert older_projects.other_home(Path(net.workspace) / "x", net) is None
    assert older_projects.other_home(tmp_path / "loose", net) is None
