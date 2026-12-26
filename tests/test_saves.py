"""A ROM project's work saved as plain files and rebuilt from them on another computer (app/saves.py): the splits,
names, headers, notes, settings and what agents learned come back, every saved match is judged again, and a save
only restores onto the same game."""

import json
import shutil
from pathlib import Path

import pytest

from decompnet.app import saves
from decompnet.app.engine import RomNetwork
from decompnet.consoles.gba import GBA, header
from decompnet.consoles.gba import split as gba_split
from decompnet.network import NetworkError
from decompnet.rom.split import Segment, SplitResult

from .test_app_engine import CLAMP, DAMAGE
from .test_gba import _header
from .test_rom import ROM, built  # noqa: F401  (fixture that builds the demo ROM)


def test_restoring_room_members_credits_does_not_reject_their_names(tmp_path, monkeypatch):
    """A room credit starts with @; opening its save used runner-name validation and aborted restoration."""
    net = RomNetwork(tmp_path / "app.db", tmp_path)
    with net.store.tx() as db:
        pid = db.execute("INSERT INTO projects(slug,name,root,config) VALUES('game','Game',?,'{}')",
                         (str(tmp_path),)).lastrowid
        db.execute("INSERT INTO functions(project_id,name,vram,size,n_insns,status,unit) "
                   "VALUES(?,'f',4096,4,1,'open','')", (pid,))
    (tmp_path / "best").mkdir()
    (tmp_path / "best" / "f.c").write_text("void f(void) {}")
    monkeypatch.setattr(net, "apply_remote_layout", lambda *args: None)
    judged = []

    def attempt(agent, name, source, slug):
        judged.append((agent.id, name, source, slug))
        return {"matched": False}

    monkeypatch.setattr(net, "attempt", attempt)
    author = "@alex.claude-opus-1"
    manifest = {"notes": [{"by": author, "text": "Try an unsigned comparison.", "function": "f"}],
                "functions": {"f": {"vram": 4096, "best_by": author}}}
    result = saves._apply(net, "game", tmp_path, manifest, lambda *_: None)
    agent, _ = net.local_agent(author)
    assert result == {"matched": 0, "best": 1, "lost": []}
    assert judged == [(net.local_agent("progress-judge")[0].id, "f", "void f(void) {}", "game")]
    assert net.store.one("SELECT agent_id FROM notes WHERE text=?", "Try an unsigned comparison.")["agent_id"] == agent.id


def test_restoring_leaves_out_ranges_whose_compiler_isnt_known(tmp_path, monkeypatch):
    """#118: a save written where a project used a compiler decompdecomp doesn't have carried its address ranges
    back unchecked, and every function in one then failed to compile with the registry's "unknown toolchain" error."""
    net = RomNetwork(tmp_path / "app.db", tmp_path)
    with net.store.tx() as db:
        db.execute("INSERT INTO projects(slug,name,root,config) VALUES('game','Game',?,'{}')", (str(tmp_path),))
    monkeypatch.setattr(net, "apply_remote_layout", lambda *args: None)
    log = []
    manifest = {"compiler_ranges": [
        {"start": 0x80000000, "end": 0x80001000, "toolchain": "msvcxx-x86_64", "flags": ["/O2"]},
        {"start": 0x80001000, "end": 0x80002000, "toolchain": "gcc-2.7.2-kmc", "flags": ["-O2"]},
    ]}
    saves._apply(net, "game", tmp_path, manifest, log.append)
    cfg = json.loads(net.store.one("SELECT config FROM projects WHERE slug='game'")["config"])
    assert [r["toolchain"] for r in cfg["compiler_ranges"]] == ["gcc-2.7.2-kmc"]
    assert any("msvcxx-x86_64" in line and "0x80000000-0x80001000" in line for line in log)


@pytest.fixture
def worked(built, tmp_path):  # noqa: F811
    """The demo game with some work done: a split, a match, a rename, a best attempt, a note, settings."""
    (tmp_path / "one").mkdir()
    net = RomNetwork(tmp_path / "one" / "decomp.db", tmp_path / "one")
    slug = net.import_rom(ROM, confirmed=True, log=lambda *_: None)
    agent, _ = net.local_agent("claude-opus-5.5-1")
    net.split_function(agent, slug, "func_800007C4", "0x800007D0")
    assert net.compile_and_diff(agent, "func_800007D0", CLAMP, slug).startswith("✅ MATCH")
    assert net.rename_symbol(agent, slug, "func_800007D0", "clamp_s32").startswith("✅")
    other = net.store.one("SELECT name FROM functions WHERE project_id=? AND status='open' ORDER BY n_insns DESC "
                          "LIMIT 1", net._project(slug)["id"])["name"]
    net.compile_and_diff(agent, other, f"void {other}(void) {{ }}", slug)
    net.release(agent, other, "tried an empty body", slug)
    net.add_note(agent, slug, "clamps to [lo, hi]", "clamp_s32")
    net.set_instructions(slug, "Name functions in snake_case.")
    net.set_claim_order(slug, "untried")
    return net, slug, other


def test_a_saved_project_comes_back_on_another_computer(worked, tmp_path):
    net, slug, other = worked
    said = saves.save(net, slug, tmp_path / "save")
    assert said["matched"] == 1 and said["best"] == 1
    manifest = json.loads((tmp_path / "save" / saves.MANIFEST).read_text())
    assert (tmp_path / "save" / "src" / "clamp_s32.c").exists() and manifest["game"]["sha1"]
    assert not any(p.suffix in (".z64", ".bin", ".iso") for p in (tmp_path / "save").rglob("*"))  # no game data
    readme = (tmp_path / "save" / "README.md").read_text()
    assert "https://github.com/decompteam/decompdecomp" in readme
    assert "AI agents were used during the decompilation" in readme
    assert f"**Platform:** {manifest['platform']}" in readme
    assert f"**Compiler:** {manifest['compiler']['toolchain']}" in readme
    assert "**Progress:** 1 matching function(s), 1 best attempt(s)" in readme
    assert "the only part of the project to share" in readme and "best/<function>.c" in readme  # what to share, what's in it

    (tmp_path / "two").mkdir()
    fresh = RomNetwork(tmp_path / "two" / "decomp.db", tmp_path / "two")
    out = saves.restore(fresh, str(tmp_path / "save"), ROM, log=lambda *_: None)
    assert out["matched"] == 1 and out["lost"] == [] and out["best"] == 1
    fn = fresh._function("clamp_s32", out["slug"])
    assert fn["status"] == "matched" and fn["vram"] == 0x800007D0  # the split and the name came back
    assert fresh.instructions(out["slug"]) == "Name functions in snake_case."
    assert fresh.claim_order(out["slug"]) == "untried"
    assert fresh._function(other, out["slug"])["best_source"]
    assert any("clamps" in r["text"] for r in fresh.store.all("SELECT text FROM notes"))
    assert fresh.store.one("SELECT COUNT(*) AS n FROM claims")["n"] == 0  # nothing left claimed


@pytest.mark.parametrize("split", [False, True])
def test_a_restore_keeps_the_names_given_to_data(built, tmp_path, split):  # noqa: F811
    """A save's names came back only where a function starts, so a match whose C names a global was lost. With no
    split or function renamed either, the names weren't looked at: the layout was already the import's."""
    net = RomNetwork(tmp_path / "one.db", tmp_path / "one")
    slug = net.import_rom(ROM, confirmed=True, log=lambda *_: None)
    agent, _ = net.local_agent("claude-opus-5.5-1")
    if split:
        net.split_function(agent, slug, "func_800007C4", "0x800007D0")
    assert net.compile_and_diff(agent, "func_80000808", DAMAGE, slug).startswith("✅ MATCH")
    assert net.rename_symbol(agent, slug, "D_8004AE34", "g_player").startswith("✅")
    assert net.rename_symbol(agent, slug, "D_800082B0", "g_named").startswith("✅")
    saves.save(net, slug, tmp_path / "save")

    fresh = RomNetwork(tmp_path / "two.db", tmp_path / "two")
    out = saves.restore(fresh, str(tmp_path / "save"), ROM, log=lambda *_: None)
    assert (out["matched"], out["lost"]) == (1, [])
    assert "g_player.hp" in fresh._function("func_80000808", out["slug"])["matched_source"]
    symbols = "SELECT name, address, size, kind FROM symbols WHERE kind!='func' ORDER BY address"
    assert [tuple(r) for r in fresh.store.all(symbols)] == [tuple(r) for r in net.store.all(symbols)]


def test_a_new_restore_adopts_saved_settings_over_fresh_import_defaults(tmp_path, monkeypatch):
    net = RomNetwork(tmp_path / "app.db", tmp_path / "workspace")
    root = tmp_path / "workspace" / "game"
    root.mkdir(parents=True)
    save = tmp_path / "save"
    (save / "include").mkdir(parents=True)
    (save / saves.MANIFEST).write_text(json.dumps({
        "format": saves.FORMAT, "title": "Game", "platform": "n64", "game": {"sha1": "demo"},
        "headers": {"": "common.h"}, "layout": [{"name": "f", "vram": 4096, "size": 4}],
        "functions": {}, "instructions": "instructions from saved project", "knowledge": [], "notes": [],
    }), encoding="utf-8")
    (save / "include/common.h").write_text("/* saved header */\n", encoding="utf-8")
    monkeypatch.setattr(saves.consoles, "identify",
                        lambda _: type("Console", (), {"read_game": lambda *args: type(
                            "Picked", (), {"info": {"sha1": "demo"}})()})())
    monkeypatch.setattr(net, "apply_remote_layout", lambda *args: None)

    def import_game(*_args, **_kwargs):
        config = {"kind": "rom", "platform": "n64", "rom": {"sha1": "demo"},
                  "instructions": "fresh import defaults"}
        with net.store.tx() as db:
            pid = db.execute("INSERT INTO projects(slug,name,root,config) VALUES('game','Game',?,?)",
                             (str(root), json.dumps(config))).lastrowid
            db.execute("INSERT INTO context_versions(project_id,version,header,created_at,unit) "
                       "VALUES(?,1,'',0,'')", (pid,))
            db.execute("INSERT INTO functions(project_id,name,vram,size,n_insns,status,unit) "
                       "VALUES(?,'f',4096,4,1,'open','')", (pid,))
        return "game"

    monkeypatch.setattr(net, "import_rom", import_game)
    result = saves.restore(net, str(save), tmp_path / "own-game.bin", log=lambda *_: None)
    assert result == {"matched": 0, "best": 0, "lost": [], "slug": "game"}
    assert net.instructions("game") == "instructions from saved project"


def test_a_restore_that_cannot_judge_leaves_no_half_imported_project(tmp_path, monkeypatch):
    """#101 review: importing and splitting happen before the save is applied; a failed restore (a known compiler
    that isn't installed here) must not leave the imported project and its folder behind."""
    from types import SimpleNamespace

    net = RomNetwork(tmp_path / "app.db", tmp_path / "workspace")
    save = tmp_path / "save"
    (save / "src").mkdir(parents=True)
    (save / "include").mkdir()
    (save / "src/f.c").write_text("void f(void) {}\n", encoding="utf-8")
    (save / "include/common.h").write_text("/* saved header */\n", encoding="utf-8")
    (save / saves.MANIFEST).write_text(json.dumps({
        "format": saves.FORMAT, "title": "Game", "platform": "n64", "game": {"sha1": "demo"},
        "headers": {"": "common.h"}, "compiler": {"toolchain": "gcc-2.7.2-kmc", "flags": []},
        "layout": [{"name": "f", "vram": 4096, "size": 4}],
        "functions": {"f": {"vram": 4096, "matched_by": ""}}, "knowledge": [], "notes": [],
    }), encoding="utf-8")
    monkeypatch.setattr(saves.consoles, "identify", lambda _: SimpleNamespace(
        read_game=lambda *_: SimpleNamespace(info={"sha1": "demo"})))
    root = tmp_path / "workspace" / "game"

    def import_game(*_args, **_kwargs):
        root.mkdir(parents=True)
        with net.store.tx() as db:
            pid = db.execute("INSERT INTO projects(slug,name,root,config) VALUES('game','Game',?,?)",
                             (str(root), json.dumps({"kind": "rom", "platform": "n64", "rom": {"sha1": "demo"}}))).lastrowid
            db.execute("INSERT INTO context_versions(project_id,version,header,created_at,unit) VALUES(?,1,'',0,'')",
                       (pid,))
            db.execute("INSERT INTO functions(project_id,name,vram,size,n_insns,status,unit) "
                       "VALUES(?,'f',4096,4,1,'open','')", (pid,))
        return "game"

    monkeypatch.setattr(net, "import_rom", import_game)
    monkeypatch.setattr(net, "apply_remote_layout", lambda *args: None)
    monkeypatch.setattr("decompnet.app.progress.toolchains.installed", lambda _: None)
    with pytest.raises(NetworkError, match="gcc-2.7.2-kmc"):
        saves.restore(net, str(save), tmp_path / "own-game", log=lambda *_: None)
    assert net.store.all("SELECT slug FROM projects") == []
    assert not root.exists()
    assert (save / saves.MANIFEST).exists()  # the user's saved folder is untouched


def test_a_save_restores_only_onto_the_same_game(worked, tmp_path):
    net, slug, _ = worked
    saves.save(net, slug, tmp_path / "save")
    other = tmp_path / "other.z64"
    data = bytearray(ROM.read_bytes())
    data[0x1000] ^= 0xFF
    other.write_bytes(bytes(data))
    (tmp_path / "x").mkdir()
    with pytest.raises(NetworkError, match="not the same game"):
        saves.restore(RomNetwork(tmp_path / "x" / "d.db", tmp_path / "x"), str(tmp_path / "save"), other,
                      log=lambda *_: None)
    shutil.rmtree(tmp_path / "save" / "src")
    (tmp_path / "save" / saves.MANIFEST).unlink()
    with pytest.raises(NetworkError, match="isn't a decompdecomp save .*or in its progress folder"):
        saves.restore(net, str(tmp_path / "save"), ROM, log=lambda *_: None)


def test_a_save_opens_from_its_project_folder(worked, tmp_path):
    """The save writes itself into the project's progress folder, so people pick the project's folder (#400): the save
    is found there, and the new project stays linked to it, not to the folder with the game and the build files."""
    net, slug, _ = worked
    progress = Path(saves.save(net, slug)["folder"])
    root = Path(net._project(slug)["root"])
    assert progress == (root / "progress").resolve() and not (root / saves.MANIFEST).exists()
    (tmp_path / "two").mkdir()
    fresh = RomNetwork(tmp_path / "two" / "decomp.db", tmp_path / "two")
    said = []
    out = saves.restore(fresh, str(root), ROM, log=said.append)
    assert out["matched"] == 1 and out["lost"] == []
    assert saves.default_folder(fresh, out["slug"]) == progress
    assert not (root / saves.MANIFEST).exists()
    assert any(f"in its progress folder: {root / 'progress'}" in line for line in said)
    assert saves.restore(net, str(root), ROM, log=lambda *_: None)["slug"] == slug  # already open here: the same link


def test_a_save_whose_manifest_cannot_be_read_says_so(tmp_path):
    (tmp_path / "progress").mkdir()
    (tmp_path / "progress" / saves.MANIFEST).write_text("<<<<<<< HEAD\n{}")
    for source in (tmp_path, tmp_path / "progress"):
        with pytest.raises(NetworkError, match="can't be read .*git merge"):
            saves.restore(None, str(source), ROM, log=lambda *_: None)


@pytest.mark.parametrize("marker", [".decomp.wtf.json", ".decomp-wtf/"])
def test_a_project_mode_folder_says_its_work_is_not_a_save(tmp_path, marker):
    """#400: a GameCube project's folder has no save in it, whichever folder is picked. A project made from scratch
    has a manifest of its own; a public decomp only decompdecomp's state folder."""
    if marker.endswith("/"):
        (tmp_path / marker).mkdir()
    else:
        (tmp_path / marker).write_text("{}")
    with pytest.raises(NetworkError, match="isn't kept as a save.*own source files and git history"):
        saves.restore(None, str(tmp_path), ROM, log=lambda *_: None)


def test_restoring_does_not_replace_newer_work_in_an_already_imported_game(worked, tmp_path, monkeypatch):
    net, slug, _ = worked
    saves.save(net, slug, tmp_path / "save")
    before = net.store.one("SELECT matched_source FROM functions WHERE name='clamp_s32'")["matched_source"]
    monkeypatch.setattr(net, "import_rom", lambda *args, **kwargs: pytest.fail("imported into existing project"))
    with pytest.raises(NetworkError, match="already open"):
        saves.restore(net, str(tmp_path / "save"), ROM, log=lambda *_: None)
    assert net.store.one("SELECT matched_source FROM functions WHERE name='clamp_s32'")["matched_source"] == before


def test_saving_to_a_chosen_folder_prunes_only_files_from_its_previous_manifest(worked, tmp_path):
    net, slug, _ = worked
    folder = tmp_path / "chosen-save"
    saves.save(net, slug, folder)
    source = folder / "src/clamp_s32.c"
    unrelated = folder / "src/contributor-notes.txt"
    unrelated.write_text("keep this")
    with net.store.tx() as db:
        db.execute("UPDATE functions SET status='open',matched_source=NULL,matched_agent_id=NULL,matched_at=NULL "
                   "WHERE name='clamp_s32'")
    saves.save(net, slug, folder)
    assert not source.exists()
    assert unrelated.read_text() == "keep this"


def test_publish_rejects_symlink_paths_before_writing(tmp_path):
    root = tmp_path / "save"
    outside = tmp_path / "outside"
    root.mkdir()
    outside.mkdir()
    try:
        (root / "src").symlink_to(outside, target_is_directory=True)
    except OSError as error:
        pytest.skip(f"symlinks are unavailable: {error}")
    with pytest.raises(NetworkError, match="symbolic links"):
        saves._publish(root, {"src/f.c": "code"})
    assert not (outside / "f.c").exists()


def test_autosave_saves_what_changed_only(worked):
    net, slug, _ = worked
    project_id = net._project(slug)["id"]
    with net.store.tx() as db:
        db.execute("UPDATE functions SET best_source='new attempt',best_score=10 WHERE id="
                   "(SELECT id FROM functions WHERE project_id=? AND status='open' ORDER BY n_insns DESC LIMIT 1)",
                   (project_id,))
    auto = saves.Autosave(net)
    assert auto.run_once() == [slug] and auto.run_once() == []
    assert any((saves.default_folder(net, slug) / "best").glob("*.c"))
    assert (saves.default_folder(net, slug) / saves.MANIFEST).exists()


def test_a_whole_decomp_folder_copied_elsewhere_keeps_its_projects(tmp_path):
    """Project folders were stored as absolute paths (/home/decomp/Decomp/... inside the old Windows install's WSL):
    a Decomp folder copied to another computer or user name finds its projects again by their names."""
    old_home, new_home = tmp_path / "old" / "Decomp", tmp_path / "new" / "Decomp"
    (old_home / "game").mkdir(parents=True)
    net = RomNetwork(old_home / "decomp.db", old_home)
    old_root = old_home / "game"
    with net.store.tx() as db:
        db.execute("INSERT INTO projects(slug, name, root, config) VALUES('game', 'Game', ?, ?)",
                   (str(old_root), json.dumps({"progress_folder": str(old_root / "progress"),
                                               "save_folder": str(old_root / "exports")})))
    # Moving the folder is an offline operation; Windows won't remove open database files.
    reader = getattr(net.store._local, "conn", None)
    if reader is not None:
        reader.close()
    net.store.conn.close()
    shutil.copytree(old_home, new_home)
    shutil.rmtree(tmp_path / "old")
    moved = RomNetwork(new_home / "decomp.db", new_home)
    assert moved.project_row("game")["root"] == str(new_home / "game")
    with moved.store.tx() as db:
        old_root = str(old_home / "game")
        db.execute("UPDATE projects SET root=?,config=? WHERE slug='game'",
                   (old_root, json.dumps({"progress_folder": str(old_home / "game" / "progress"),
                                          "save_folder": str(old_home / "game" / "exports")})))
    assert moved.find_moved_projects() == ["game"]
    cfg = moved.cfg(moved.project_row("game"))
    assert cfg["progress_folder"] == str(new_home / "game" / "progress")
    assert cfg["save_folder"] == str(new_home / "game" / "exports")
    assert saves.default_folder(moved, "game") == new_home / "game" / "progress"


def test_restoring_an_old_manifest_preserves_why_a_function_was_set_aside(tmp_path, monkeypatch):
    net = RomNetwork(tmp_path / "app.db", tmp_path)
    with net.store.tx() as db:
        pid = db.execute("INSERT INTO projects(slug,name,root,config) VALUES('game','Game',?,'{}')",
                         (str(tmp_path),)).lastrowid
        function_id = db.execute("INSERT INTO functions(project_id,name,vram,size,n_insns,status,unit,meta) "
                                 "VALUES(?,'f',4096,4,1,'open','',?)",
                                 (pid, json.dumps({"keep": "this metadata"}))).lastrowid
    monkeypatch.setattr(net, "apply_remote_layout", lambda *args: None)
    saves._apply(net, "game", tmp_path, {
        "layout": [{"name": "f", "vram": 4096, "size": 4}],
        "set_aside": [{"name": "f", "vram": 4096, "asm_code": "agents set it aside",
                       "not_c": {"alex": {"model": "claude", "why": "no C expression matches", "t": 1.0}}}],
        "functions": {},
    }, lambda *_: None)
    row = net.store.one("SELECT status,meta FROM functions WHERE id=?", function_id)
    assert row["status"] == "asm"
    assert json.loads(row["meta"]) == {
        "keep": "this metadata", "asm_code": "agents set it aside",
        "not_c": {"alex": {"model": "claude", "why": "no C expression matches", "t": 1.0}},
    }


def test_a_project_mode_games_save_writes_its_closest_attempts(tmp_path):
    """#43: a DS project had no Save, and its near-misses (97-99.9%) were only in the database. Its save writes each
    open function's closest attempt, saying how close it is and where it belongs; matched C is the project's own."""
    import json

    from decompnet.app import saves
    from decompnet.app.engine import RomNetwork

    net = RomNetwork(tmp_path / "app.db", tmp_path / "ws")
    root = tmp_path / "ws" / "p"
    root.mkdir(parents=True)
    (root / "objdiff.json").write_text(json.dumps({"units": []}))
    net.forks._register("p", "P", "fork", root, {"kind": "fork", "platform": "nds", "ready": True}, "x")
    agent, _ = net.local_agent("claude-sonnet-5-5-1")
    with net.store.tx() as db:
        db.execute("INSERT INTO functions(project_id,name,size,n_insns,status,unit,best_source,best_score,best_agent_id,"
                   "meta) VALUES(1,'f',40,10,'open','u','int f(void) { return 1; }',30,?,?)",
                   (agent.id, json.dumps({"source": "src/auto/u.c"})))
        db.execute("INSERT INTO functions(project_id,name,size,n_insns,status,unit,matched_source) "
                   "VALUES(1,'g',8,2,'matched','u','void g(void) {}')")
    said = saves.save(net, "p")
    assert said["best"] == 1 and said["folder"] == str(root / "progress")
    best = (root / "progress" / "best" / "f.c").read_text()
    assert "97.0% match" in best and "claude-sonnet-5-5-1" in best and "src/auto/u.c" in best and "return 1;" in best
    assert not (root / "progress" / "best" / "g.c").exists() and (root / "progress" / "README.md").exists()


def _tiny_gba(tmp_path, monkeypatch) -> tuple:
    """A tiny GBA game (no game's bytes) whose import finds only `real` and `other`: Thumb code at 0x100 it misses,
    which returns early and goes on, and a literal-pool word after `real` that no function holds."""
    base = header.BASE
    rom = bytearray(_header() + bytes(0x200))
    rom[0xC0:0xC4] = bytes.fromhex("00b500bd")  # real: push {lr}; pop {pc}
    rom[0xC4:0xC8] = (base + 0x123).to_bytes(4, "little")
    rom[0x100:0x10C] = bytes.fromhex("00b5002800d000bd012000bd")  # push; cmp r0, #0; beq; pop {pc}; movs; pop {pc}
    rom[0x140:0x144] = bytes.fromhex("10b510bd")  # other: push {r4, lr}; pop {r4, pc}
    game = tmp_path / "game.gba"
    game.write_bytes(rom)
    found = [gba_split.GbaFunction(name, base + off, off, bytes(rom[off:off + 4]), f"\tthumb_func_start {name}\n", 2,
                                   True, [], False, "rom") for name, off in (("real", 0xC0), ("other", 0x140))]
    result = SplitResult(found, [], [Segment("rom", 0, len(rom), base)], {}, tmp_path / "functions.cfg", "", "", "gba",
                         0, "")
    monkeypatch.setattr(GBA, "split_game", lambda *args, **kwargs: result)
    return game, bytes(rom)


def _restore_tiny_gba(tmp_path, game, change) -> tuple:
    """Save the tiny game's project, `change` the save's layout, and open the save as another computer would."""
    net = RomNetwork(tmp_path / "app.db", tmp_path)
    slug = net.import_rom(game, confirmed=True, log=lambda *_: None)
    saves.save(net, slug, tmp_path / "save")
    manifest = json.loads((tmp_path / "save" / saves.MANIFEST).read_text())
    change(manifest["layout"])
    (tmp_path / "save" / saves.MANIFEST).write_text(json.dumps(manifest, indent=1) + "\n")
    fresh = RomNetwork(tmp_path / "fresh.db", tmp_path / "fresh")
    said: list[str] = []
    saves.restore(fresh, str(tmp_path / "save"), game, log=said.append)
    return fresh, said


def _functions(net) -> dict:
    return {r["name"]: (r["vram"], r["size"], r["target"], r["status"])
            for r in net.store.all("SELECT name, vram, size, target, status FROM functions")}


def test_a_restore_puts_back_a_saved_function_this_import_did_not_find(tmp_path, monkeypatch):
    """#401: a function an agent added where the import found none is in the save's layout. Opening the save reads it
    from the game's bytes over its saved extent (past its early return), not to the first return."""
    game, rom = _tiny_gba(tmp_path, monkeypatch)
    fresh, said = _restore_tiny_gba(tmp_path, game, lambda layout: layout.append(
        {"name": "added", "vram": header.BASE + 0x100, "size": 12, "status": "open"}))
    assert _functions(fresh)["added"] == (header.BASE + 0x100, 12, rom[0x100:0x10C], "open")
    assert fresh.store.one("SELECT size FROM symbols WHERE name='added' AND kind='func'")["size"] == 12
    assert "put back 1 saved function(s) this import didn't find" in said
    assert not any(line.startswith("left") for line in said), said


def test_a_restore_leaves_out_a_saved_function_whose_bytes_another_function_holds(tmp_path, monkeypatch):
    """A saved function outside every function here that runs into `other` is left out with a line naming both, and
    `other` keeps its bytes. A saved split inside a function is still a split, with no such line."""
    game, rom = _tiny_gba(tmp_path, monkeypatch)
    fresh, said = _restore_tiny_gba(tmp_path, game, lambda layout: layout.extend([
        {"name": "late", "vram": header.BASE + 0x13C, "size": 8, "status": "open"},
        {"name": "real_tail", "vram": header.BASE + 0xC2, "size": 2, "status": "open"}]))
    functions = _functions(fresh)
    assert "late" not in functions and functions["other"] == (header.BASE + 0x140, 4, rom[0x140:0x144], "open")
    assert functions["real"][:2] == (header.BASE + 0xC0, 2) and functions["real_tail"][:2] == (header.BASE + 0xC2, 2)
    assert [line for line in said if line.startswith("left")] == [
        "left out the saved function late at 0x0800013C: other holds some of its bytes"]


def test_a_restore_runs_a_function_on_to_its_saved_end_over_bytes_no_function_holds(tmp_path, monkeypatch):
    """A saved `real` that takes the pool word after it gets those bytes back. A saved end that runs into another
    function, or a matched function's, is left with a line saying why."""
    game, rom = _tiny_gba(tmp_path, monkeypatch)

    def longer(layout):
        next(entry for entry in layout if entry["name"] == "real")["size"] = 8

    fresh, said = _restore_tiny_gba(tmp_path, game, longer)
    assert _functions(fresh)["real"] == (header.BASE + 0xC0, 8, rom[0xC0:0xC8], "open")
    assert "ran 1 function(s) on to their saved end" in said
    slug = fresh.store.one("SELECT slug FROM projects")["slug"]
    with fresh.store.tx() as db:
        db.execute("UPDATE functions SET status='matched' WHERE name='other'")
    said = []
    fresh.apply_remote_layout(slug, [{"name": "real", "vram": header.BASE + 0xC0, "size": 0x84},
                                     {"name": "other", "vram": header.BASE + 0x140, "size": 8}], [], said.append)
    assert said == ["left real at 0x080000C0 ending at 0x080000C8, not at its saved end 0x08000144: other holds the "
                    "bytes up to it",
                    "left other at 0x08000140 ending at 0x08000144, not at its saved end 0x08000148: it's matched"]
    assert [_functions(fresh)[name][1] for name in ("real", "other")] == [8, 4]


def test_a_restore_leaves_out_a_saved_function_whose_bytes_arent_code(tmp_path, monkeypatch):
    """#401's review: bytes inside the game that no instruction decodes from (0xFF, as erased flash) are no function,
    exact or not; the restore leaves the saved one out with a line saying so. Before, it took them as one."""
    game, rom = _tiny_gba(tmp_path, monkeypatch)
    rom = rom[:0x180] + b"\xff" * 16 + rom[0x190:]
    game.write_bytes(rom)
    assert gba_split.function_at(rom, header.BASE + 0x180, header.BASE + 0x190, "blank", exact=True) is None
    assert gba_split.function_at(rom, header.BASE + 0x180, header.BASE + 0x190, "blank") is None
    fresh, said = _restore_tiny_gba(tmp_path, game, lambda layout: layout.append(
        {"name": "blank", "vram": header.BASE + 0x180, "size": 16, "status": "open"}))
    assert "blank" not in _functions(fresh)
    assert [line for line in said if line.startswith("left")] == [
        "left out the saved function blank at 0x08000180: the game's bytes there aren't code"]


def test_a_function_with_no_size_here_is_not_run_on_to_its_saved_end(tmp_path, monkeypatch):
    """#401's review: a row whose size is NULL is left as it is, as saves.py's own join does, not compared with the
    saved size (a TypeError before)."""
    game, _ = _tiny_gba(tmp_path, monkeypatch)
    net = RomNetwork(tmp_path / "app.db", tmp_path)
    slug = net.import_rom(game, confirmed=True, log=lambda *_: None)
    with net.store.tx() as db:
        db.execute("UPDATE functions SET size=NULL WHERE name='real'")
    said: list[str] = []
    net.apply_remote_layout(slug, [{"name": "real", "vram": header.BASE + 0xC0, "size": 8}], [], said.append)
    assert net.store.one("SELECT size FROM functions WHERE name='real'")["size"] is None
    assert not any(line.startswith("left") for line in said), said


def test_a_function_with_no_size_here_does_not_stop_a_saved_function_being_put_back(tmp_path, monkeypatch):
    """A row whose size is NULL holds no bytes anyone knows of: a saved function after it, where this import found
    none, is still put back. (Its range was added up to say who holds the saved one's bytes: a TypeError before.)"""
    game, rom = _tiny_gba(tmp_path, monkeypatch)
    net = RomNetwork(tmp_path / "app.db", tmp_path)
    slug = net.import_rom(game, confirmed=True, log=lambda *_: None)
    with net.store.tx() as db:
        db.execute("UPDATE functions SET size=NULL WHERE name='real'")
    said: list[str] = []
    net.apply_remote_layout(slug, [{"name": "added", "vram": header.BASE + 0x100, "size": 12}], [], said.append)
    assert net.store.one("SELECT size FROM functions WHERE name='added'")["size"] == 12
    assert not any(line.startswith("left") for line in said), said


def test_a_function_with_no_size_in_the_layout_is_left_as_it_is_here(tmp_path, monkeypatch):
    """A layout that says no size for a function (a room's host, whose row's size is NULL: its layout gives it as it
    is): the function here keeps its own, rather than being run on to an end nobody knows, and one of them this
    import found none of isn't put back (a TypeError before, both)."""
    game, _ = _tiny_gba(tmp_path, monkeypatch)
    net = RomNetwork(tmp_path / "app.db", tmp_path)
    slug = net.import_rom(game, confirmed=True, log=lambda *_: None)
    said: list[str] = []
    net.apply_remote_layout(slug, [{"name": "real", "vram": header.BASE + 0xC0, "size": None},
                                   {"name": "added", "vram": header.BASE + 0x100, "size": None}], [], said.append)
    assert net.store.one("SELECT size FROM functions WHERE name='real'")["size"] == 4
    assert "added" not in _functions(net)
    assert not any(line.startswith(("left", "ran", "put back")) for line in said), said


def test_a_room_guest_takes_the_hosts_function_its_import_did_not_find(tmp_path, monkeypatch):
    """#107: the host's layout is authoritative. A function the host's agent added where the import found none comes
    to a guest whose import missed it too, as the room's layout (collab.py's `functions` and `symbols`)."""
    game, rom = _tiny_gba(tmp_path, monkeypatch)
    host = RomNetwork(tmp_path / "host.db", tmp_path / "host")
    host_slug = host.import_rom(game, confirmed=True, log=lambda *_: None)
    agent, _ = host.local_agent("host-agent")
    said = host.split_function(agent, host_slug, "real", f"0x{header.BASE + 0x100:08X}", "added")
    assert said.startswith("✅ new function"), said
    pid = host.project_row(host_slug)["id"]
    functions = [dict(r) for r in host.store.all("SELECT name, vram, size FROM functions WHERE project_id=? "
                                                  "ORDER BY vram", pid)]
    guest = RomNetwork(tmp_path / "guest.db", tmp_path / "guest")
    guest_slug = guest.import_rom(game, confirmed=True, log=lambda *_: None)
    guest.apply_remote_layout(guest_slug, functions, host.layout_symbols(pid))
    assert _functions(guest)["added"] == _functions(host)["added"]


@pytest.mark.parametrize("own_symbol", [False, True])
@pytest.mark.parametrize("data_symbol", [False, True])
def test_a_data_name_that_a_functions_symbol_has_here_moves_to_the_data(tmp_path, monkeypatch, own_symbol, data_symbol):
    """#448's review: `state` is only a symbol at `real`'s address here, and data's name in the save. The data takes
    it, `real` keeps a symbol under its own name, and C that said `state` says `real`. Before, the restore failed on
    the unique name, or the function's symbol was lost."""
    game, _ = _tiny_gba(tmp_path, monkeypatch)
    net = RomNetwork(tmp_path / "app.db", tmp_path)
    slug = net.import_rom(game, confirmed=True, log=lambda *_: None)
    pid, real, data = net.project_row(slug)["id"], header.BASE + 0xC0, header.BASE + 0x180
    with net.store.tx() as db:
        db.execute("DELETE FROM symbols WHERE name='real' AND ?", (not own_symbol,))
        for name, address, kind in [("state", real, "func")] + [(f"D_{data:08X}", data, "data")] * data_symbol:
            db.execute("INSERT INTO symbols(project_id,name,address,size,kind) VALUES(?,?,?,4,?)",
                       (pid, name, address, kind))
        db.execute("UPDATE functions SET best_source=? WHERE name='other'", (f"state(); D_{data:08X}++;",))
    net._syms.pop(pid, None)
    net.apply_remote_layout(slug, [], [{"name": "state", "address": data, "size": 4, "kind": "data"}])
    symbols = {r["name"]: r["address"] for r in net.store.all("SELECT name, address FROM symbols")}
    assert symbols == {"real": real, "other": header.BASE + 0x140, "state": data}
    assert net._function("other", slug)["best_source"] == "real(); state++;"


def test_a_saved_symbol_may_leave_out_its_size_and_kind(tmp_path, monkeypatch):
    """progress._manifest accepts one without them, as data of no known size; the restore took that for an error."""
    game, _ = _tiny_gba(tmp_path, monkeypatch)
    net = RomNetwork(tmp_path / "app.db", tmp_path)
    slug = net.import_rom(game, confirmed=True, log=lambda *_: None)
    net.apply_remote_layout(slug, [], [{"name": "state", "address": header.BASE + 0x180}])
    row = net.store.one("SELECT address, size, kind FROM symbols WHERE name='state'")
    assert tuple(row) == (header.BASE + 0x180, 0, "data")


def test_join_saved_layout_skips_when_the_same_layout_lists_the_split_tail(tmp_path):
    """#169: a stale parent entry whose extent covers a split tail that the same layout still lists must not try to
    rejoin that tail across a gap or destroy a matched tail; removing the tail from the layout still refuses it."""
    from pathlib import Path

    from decompnet.rom import split

    net = RomNetwork(tmp_path / "app.db", tmp_path)
    cfg = {"kind": "rom", "platform": "ps", "rom": {"sha1": "demo"}}
    with net.store.tx() as db:
        pid = db.execute("INSERT INTO projects(slug,name,root,config) VALUES('game','Game',?,?)",
                         (str(tmp_path / "game"), json.dumps(cfg))).lastrowid
        db.execute("INSERT INTO context_versions(project_id,version,header,created_at,unit) VALUES(?,1,'',0,'')",
                   (pid,))
        for name, address, size, status, matched in (
            ("ovl_b_func", 0x0FF0, 12, "open", None),
            ("ovl_b_tail", 0x1000, 16, "matched", "int ovl_b_tail(void) { return 1; }"),
        ):
            fn = split.RomFunction(name, address, address - 0x0FF0, "", [
                split.AsmLine(address - 0x0FF0, address, 0x24020001, "addiu", "$v0, $zero, 1")], Path("unused.s"))
            db.execute("INSERT INTO functions(project_id,name,vram,size,n_insns,status,unit,asm,matched_source) "
                       "VALUES(?,?,?,?,1,?,'ovl_b',?,?)",
                       (pid, name, address, size, status, net._asm_source(fn), matched))
    net.reader = lambda proj: lambda address, n: b"\0\0\0\1"
    before = [dict(r) for r in net.store.all("SELECT name,vram,size,status FROM functions ORDER BY name")]
    saves._join_saved_layout(net, net._project("game"), [
        {"name": "ovl_b_func", "vram": 0x0FF0, "size": 32, "status": "open"},
        {"name": "ovl_b_tail", "vram": 0x1000, "size": 16, "status": "open"},
    ])
    assert [dict(r) for r in net.store.all("SELECT name,vram,size,status FROM functions ORDER BY name")] == before
    with pytest.raises(NetworkError, match="already matches"):
        saves._join_saved_layout(net, net._project("game"), [
            {"name": "ovl_b_func", "vram": 0x0FF0, "size": 32, "status": "open"},
        ])
