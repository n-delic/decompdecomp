"""A collaborator's files take precedence over SQLite, without an import button or a second on-disk copy."""

import contextlib
import errno
import json
import os
import shutil
import subprocess
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from decompnet.app import saves
from decompnet.app.engine import RomNetwork
from decompnet.app.progress import Progress, _manifest, _read, _repair
from decompnet.network import NetworkError
from decompnet.rom import split


@pytest.fixture
def project(tmp_path, monkeypatch):
    # One verification lane: these tests stand in for "every lane is busy" by taking the slot themselves.
    # Several lanes: tests/test_progress_import_admission.py.
    monkeypatch.setenv("DECOMP_VERIFICATION_PROJECTS", "1")
    net = RomNetwork(tmp_path / "app.db", tmp_path)
    cfg = {"kind": "rom", "platform": "n64", "rom": {"sha1": "demo"}, "instructions": "old"}
    with net.store.tx() as db:
        pid = db.execute("INSERT INTO projects(slug,name,root,config) VALUES('game','Game',?,?)",
                         (str(tmp_path / "game"), json.dumps(cfg))).lastrowid
        db.execute("INSERT INTO context_versions(project_id,version,header,created_at,unit) VALUES(?,1,'',0,'')", (pid,))
        for name, address in (("f", 4096), ("g", 4100)):
            db.execute("INSERT INTO functions(project_id,name,vram,size,n_insns,status,unit) "
                       "VALUES(?,?,?,4,1,'open','')", (pid, name, address))
    monkeypatch.setattr(net, "apply_remote_layout", lambda *args: None)
    judged = []

    def attempt(agent, name, source, slug):
        judged.append((name, source))
        if source == "compile error":
            return {"matched": False}
        matched = "good" in source and "broken" not in net._context(pid)["header"]
        with net.store.tx() as db:
            db.execute("UPDATE functions SET status=?,matched_source=?,best_source=?,best_score=? "
                       "WHERE project_id=? AND name=?",
                       ("matched" if matched else "open", source if matched else None, source,
                        0 if matched else 10, pid, name))
        return {"matched": matched}

    def recheck(proj, header, fn, source):
        judged.append((fn["name"], source))
        matched = "good" in source and "broken" not in header
        return matched, None if source == "compile error" else 0 if matched else 10, None

    monkeypatch.setattr(net, "attempt", attempt)
    monkeypatch.setattr(net, "_saved_match_verdict", recheck)
    net.progress.sync("game", force=True)
    return net, saves.default_folder(net, "game"), judged


def manifest(folder, **changes):
    path = folder / saves.MANIFEST
    data = json.loads(path.read_text())
    data.update(changes)
    path.write_text(json.dumps(data), encoding="utf-8")


def test_a_best_draft_improved_while_its_saved_draft_is_judged_is_published(project, monkeypatch):
    """The permuter improved a best draft while the saved judge compiled the folder's older one. The folder kept the
    older draft while the baseline recorded the newer one as published, so every later import (any other file
    changing) compiled the old draft again: hundreds of identical compiles an hour on an N64 game."""
    net, folder, judged = project
    pid = net._project("game")["id"]

    def attempt(agent, name, source, slug):
        judged.append((name, source))
        matched = "good" in source
        with net.store.tx() as db:
            db.execute("UPDATE functions SET status=?,matched_source=?,best_source=?,best_score=? "
                       "WHERE project_id=? AND name=?", ("matched" if matched else "open", source if matched else None,
                                                        source, 0 if matched else 10, pid, name))
            if name == "g":  # meanwhile a local search found a better draft
                db.execute("UPDATE functions SET best_source='better draft',best_score=5 WHERE project_id=? AND name='g'",
                           (pid,))
        return {"matched": matched}
    monkeypatch.setattr(net, "attempt", attempt)

    (folder / "best").mkdir(exist_ok=True)
    (folder / "best/g.c").write_text("older draft\n", encoding="utf-8")
    net.progress.sync("game", force=True)
    assert judged == [("g", "older draft\n")]
    assert net._function("g", "game")["best_source"] == "better draft"
    assert (folder / "best/g.c").read_text() == "better draft\n"

    # Another contribution starts an import pass: only its own function is judged.
    (folder / "src").mkdir(exist_ok=True)
    (folder / "src/f.c").write_text("good f\n", encoding="utf-8")
    net.progress.sync("game", force=True)
    assert judged == [("g", "older draft\n"), ("f", "good f\n")]
    assert net._function("f", "game")["status"] == "matched"
    assert net._function("g", "game")["best_source"] == "better draft"
    assert not net.progress.sync("game", force=True)


def _identical_saved_match(net, folder):
    """f matched in the database, and its saved C arriving on disk outside the sync's record (a recovery, a pull of
    the same bytes): the import would compile it only to say it matches again."""
    with net.store.tx() as db:
        db.execute("UPDATE functions SET status='matched',matched_source='good local',best_source='good local',"
                   "best_score=0,matched_at=? WHERE name='f'", (time.time(),))
    net.progress.sync("game", force=True)
    assert (folder / "src/f.c").read_text() == "good local\n"
    pid = net._project("game")["id"]
    net.progress._baseline(pid).disk.files.pop("src/f.c")
    net.progress.signatures.pop("game", None)
    return pid


def _last_recheck(net, pid, when):
    with net.project_store(pid).tx() as db:
        db.execute("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                   (f"saved_recheck_at:{pid}", repr(when)))


def test_unchanged_saved_matches_are_rechecked_at_most_once_an_interval(project):
    net, folder, judged = project
    pid = _identical_saved_match(net, folder)
    _last_recheck(net, pid, time.time())
    net.progress.sync("game", force=True)
    assert judged == []  # not due: the CPU stays with new matches
    assert net._function("f", "game")["status"] == "matched"
    assert net._function("f", "game")["matched_source"] == "good local"
    # A changed file is judged at once, while the unchanged one still waits.
    (folder / "best").mkdir(exist_ok=True)
    (folder / "best/g.c").write_text("contributed draft\n", encoding="utf-8")
    net.progress.sync("game", force=True)
    assert judged == [("g", "contributed draft\n")]
    # Once the interval has passed, the next import checks the waiting one too, once.
    _last_recheck(net, pid, time.time() - 61 * 60)
    (folder / "best/g.c").write_text("another draft\n", encoding="utf-8")
    net.progress.sync("game", force=True)
    assert sorted(judged[1:]) == [("f", "good local\n"), ("g", "another draft\n")]
    assert net._function("f", "game")["status"] == "matched"
    assert net.project_store(pid).one("SELECT 1 FROM settings WHERE key=?", f"saved_recheck_pending:{pid}") is None


def test_a_zero_recheck_interval_checks_unchanged_saved_matches_on_every_sync(project):
    net, folder, judged = project
    net.progress.recheck_minutes = 0
    pid = _identical_saved_match(net, folder)
    _last_recheck(net, pid, time.time())
    net.progress.sync("game", force=True)
    assert judged == [("f", "good local\n")]


def test_paused_saved_match_rechecks_keep_due_work_and_judge_new_matches(project):
    net, folder, judged = project
    pid = _identical_saved_match(net, folder)
    _last_recheck(net, pid, time.time() - 61 * 60)
    net.progress.matched_rechecks_paused = True
    (folder / "src/g.c").write_text("good new match", encoding="utf-8")

    net.progress.sync("game", force=True)

    assert judged == [("g", "good new match")]
    assert net._function("f", "game")["status"] == "matched"
    assert net._function("g", "game")["status"] == "matched"
    assert len(net.progress._pending_match_checks(net.store, pid)) == 1

    # The paused queue survives restarting, and resuming drains it even
    # when the files have not changed since the previous sync.
    net.progress = Progress(net)
    net.progress.matched_rechecks_paused = True
    assert not net.progress.sync("game", force=True)
    net.progress.matched_rechecks_paused = False
    net.progress.sync("game", force=True)
    assert judged == [("g", "good new match"), ("f", "good local\n")]
    assert not net.progress._pending_match_checks(net.store, pid)


@pytest.mark.parametrize("saved_edit", ["new saved source", None])
def test_paused_saved_match_rechecks_preserve_edits_until_resume(project, saved_edit):
    net, folder, judged = project
    pid = _identical_saved_match(net, folder)
    net.progress.matched_rechecks_paused = True
    source = folder / "src/f.c"
    if saved_edit is None:
        net.progress.sync("game", force=True)
        source.unlink()
    else:
        source.write_text(saved_edit, encoding="utf-8")

    net.progress.sync("game", force=True)
    (folder / "src/g.c").write_text("good g", encoding="utf-8")
    net.progress.sync("game", force=True)
    assert judged == [("g", "good g")]
    assert net._function("f", "game")["matched_source"] == "good local"
    assert (source.read_text() if source.exists() else None) == saved_edit
    assert len(net.progress._pending_match_checks(net.store, pid)) == 1

    net.progress.matched_rechecks_paused = False
    net.progress.sync("game", force=True)
    assert net._function("f", "game")["status"] == "open"
    assert not net.progress._pending_match_checks(net.store, pid)


def test_pausing_after_interruption_keeps_match_checks_for_changed_headers(project, monkeypatch):
    net, folder, judged = project
    pid = _identical_saved_match(net, folder)
    (folder / "include/common.h").write_text("broken saved header", encoding="utf-8")
    verdict = net._saved_match_verdict

    def unavailable(*_args, **_kwargs):
        raise NetworkError("the compiler was cancelled")

    monkeypatch.setattr(net, "_saved_match_verdict", unavailable)
    with pytest.raises(NetworkError, match="Saved files are retained"):
        net.progress.sync("game", force=True)
    assert len(net.progress._pending_match_checks(net.store, pid)) == 1

    net.progress.matched_rechecks_paused = True
    (folder / "best").mkdir(exist_ok=True)
    (folder / "best/g.c").write_text("new draft under changed header", encoding="utf-8")
    net.progress.sync("game", force=True)
    assert judged == [("g", "new draft under changed header")]
    assert net._function("f", "game")["status"] == "matched"

    monkeypatch.setattr(net, "_saved_match_verdict", verdict)
    net.progress.matched_rechecks_paused = False
    net.progress.sync("game", force=True)
    assert net._function("f", "game")["status"] == "open"
    assert not net.progress._pending_match_checks(net.store, pid)


def test_metadata_pull_keeps_already_verified_local_matches(project):
    net, folder, judged = project
    with net.store.tx() as db:
        db.execute("UPDATE functions SET status='matched',matched_source='good local',best_source='good local',"
                   "best_score=0,matched_at=? WHERE name='f'", (time.time(),))
    # This collaborator changed only instructions, while a local match has not yet
    # been published. Exporting that verified C must not reopen/rejudge it.
    manifest(folder, instructions='new collaborator instructions')
    assert net.progress.sync('game', force=True)
    assert net._function('f', 'game')['status'] == 'matched'
    assert net._function('f', 'game')['matched_source'] == 'good local'
    assert judged == []
    assert net.instructions('game') == 'new collaborator instructions'
    assert (folder/'src/f.c').read_text() == 'good local\n'
    assert not net.progress.sync('game', force=True)


def test_long_template_names_survive_saves_edits_and_deletions(project):
    net, folder, judged = project
    name = "lower_bound__" + "template_argument_" * 40
    with net.store.tx() as db:
        db.execute("UPDATE functions SET name=?,best_source='near miss',best_score=10 WHERE name='f'", (name,))
    net.progress.sync("game", force=True)
    file = saves._source_file(name)
    assert len(file.encode()) < 255
    assert saves._source_file(name + "other") != file
    assert (folder / "best" / file).read_text() == "near miss\n"
    assert name == json.loads((folder / saves.MANIFEST).read_text())["layout"][0]["name"]

    # A fresh process must resolve the shortened file through the full names in the layout.
    net.progress = Progress(net)
    net.progress.sync("game", force=True)
    (folder / "best" / file).write_text("good edited", encoding="utf-8")
    net.progress.sync("game", force=True)
    assert judged[-1] == (name, "good edited")
    with net.store.tx() as db:
        db.execute("UPDATE functions SET matched_source='good local',best_source='good local' WHERE name=?", (name,))
    net.progress.sync("game", force=True)
    assert (folder / "src" / file).read_text() == "good local\n"
    export = folder.parent / "export"
    saves.save(net, "game", export)
    assert saves._saved_source(export, None, "src/" + file) == "good local\n"
    assert "src/" + file in saves._read_owned(export)
    (folder / "src" / file).unlink()
    (folder / "best" / file).unlink(missing_ok=True)
    net.progress.sync("game", force=True)
    assert net._function(name, "game")["matched_source"] is None


def test_portable_source_names_preserve_names_that_already_fit():
    assert saves._source_file("f" * 249) == "f" * 249 + ".c"
    assert len((saves._source_file("f" * 250) + ".tmp").encode()) <= 255


def test_repair_keeps_a_shortened_file_for_a_known_long_symbol(tmp_path):
    name = "lower_bound__" + "template_argument_" * 40
    file = saves._source_file(name)

    # Execute the real metadata query so this guard covers both direct and
    # aggregate transport, rather than depending on a Store.all-only stub.
    import sqlite3
    with sqlite3.connect(':memory:') as connection:
        connection.row_factory = sqlite3.Row
        connection.execute('CREATE TABLE functions(project_id INTEGER, name TEXT, vram INTEGER, size INTEGER, status TEXT)')
        connection.execute('INSERT INTO functions VALUES(1,?,NULL,NULL,NULL)', (name,))
        store = SimpleNamespace(one=lambda query, pid: connection.execute(query, (pid,)).fetchone())
        disk = {saves.MANIFEST: json.dumps({"layout": [{"name": "g"}]}), f"src/{file}": "edited source"}
        repaired = _repair(SimpleNamespace(store=store), 1, tmp_path, disk, lambda *_: None)

    assert f"src/{file}" in repaired
    assert not (tmp_path / "unlisted" / "src" / file).exists()


def test_saved_c_of_a_function_the_layout_lacks_is_added_to_the_layout(project):
    """An N64 game's split function had its C saved to src/ while the folder's layout kept the entries from before
    the split: every sync refused the folder ("Add func_… to the function layout"), and since each tool call syncs
    first, every helper's every tool failed. The database knows the function: the folder's layout gets it."""
    net, folder, judged = project
    pid = net._project("game")["id"]
    with net.store.tx() as db:
        db.execute("INSERT INTO functions(project_id,name,vram,size,n_insns,status,unit) "
                   "VALUES(?,'h',4104,8,2,'open','')", (pid,))
    (folder / "src").mkdir(exist_ok=True)
    (folder / "src/h.c").write_text("good C for h", encoding="utf-8")
    net.progress.sync("game", force=True)  # (no "Add h to the function layout")
    layout = json.loads((folder / saves.MANIFEST).read_text())["layout"]
    assert {"name": "h", "vram": 4104, "size": 8, "status": "open"} in layout
    assert [entry["name"] for entry in layout] == ["f", "g", "h"]
    assert ("h", "good C for h") in judged and net._function("h", "game")["status"] == "matched"
    assert (folder / saves.NOTES_FILE).exists()
    assert not net.progress.sync("game", force=True)


def test_unlisted_shortened_filename_error_names_the_full_function(project):
    net, folder, _ = project
    name = "lower_bound__" + "template_argument_" * 40
    file = saves._source_file(name)
    with net.store.tx() as db:
        db.execute("UPDATE functions SET name=? WHERE name='f'", (name,))
    files = _read(folder)
    data = json.loads(files[saves.MANIFEST])
    data["layout"] = []
    data["functions"] = {}
    files[saves.MANIFEST] = json.dumps(data)
    files[f"src/{file}"] = "edited source"
    cfg = net.cfg(net.store.one("SELECT * FROM projects WHERE slug='game'"))
    with pytest.raises(NetworkError, match=name):
        _manifest(files, cfg, {name})


@pytest.mark.parametrize("kind", ["rom", "fork"])
def test_manual_save_locations_survive_restart_and_belong_to_one_project(project, tmp_path, kind):
    net, folder, _ = project
    with net.store.tx() as db:
        cfg = dict(net.cfg(net.store.one("SELECT * FROM projects WHERE slug='game'")), kind=kind)
        db.execute("UPDATE projects SET config=? WHERE slug='game'", (json.dumps(cfg),))
        db.execute("INSERT INTO projects(slug,name,root,config) VALUES('other','Other',?,?)",
                   (str(tmp_path / "other"), json.dumps(cfg)))
    chosen = tmp_path / "saved-game"
    saves.save(net, "game", chosen)
    reopened = RomNetwork(tmp_path / "app.db", tmp_path)
    assert saves.save_folder(reopened, "game") == chosen.resolve()
    assert saves.save_folder(reopened, "other") == tmp_path / "other" / "progress"
    assert saves.default_folder(reopened, "game") == folder
    if kind == "rom":
        assert "save_folder" not in json.loads((chosen / saves.MANIFEST).read_text())
    saves.save(net, "game")  # clearing the field restores the project's default
    assert saves.save_folder(net, "game") == folder.resolve()
    assert "save_folder" not in net.cfg(net.store.one("SELECT * FROM projects WHERE slug='game'"))


@pytest.mark.parametrize('source,expected', [('good local', 'matched'), ('different local', 'open')])
def test_metadata_pull_judges_unpublished_local_best_even_without_disk_code(project, source, expected):
    net, folder, judged = project
    with net.store.tx() as db:
        db.execute("UPDATE functions SET best_source=?,best_score=10 WHERE name='f'", (source,))
    manifest(folder, instructions='new instructions')
    assert net.progress.sync('game', force=True)
    assert ('f', source+'\n') in judged
    assert net._function('f', 'game')['status'] == expected
    assert net._function('f', 'game')['best_source'] == source+'\n'
    assert not net.progress.sync('game', force=True)


def test_a_new_source_is_discovered_without_editing_the_function_index(project):
    net, folder, judged = project
    (folder / "src").mkdir()
    (folder / "src/f.c").write_text("good C", encoding="utf-8")
    assert net.progress.sync("game", force=True)
    assert judged == [("f", "good C")]
    assert net._function("f", "game")["status"] == "matched"
    assert not net.progress.sync("game", force=True)


def test_editing_a_match_rejudges_it_and_preserves_a_failed_contribution(project):
    net, folder, judged = project
    (folder / "src").mkdir()
    path = folder / "src/f.c"
    path.write_text("good original", encoding="utf-8")
    net.progress.sync("game", force=True)
    path.write_text("different C", encoding="utf-8")
    net.progress.sync("game", force=True)
    assert net._function("f", "game")["status"] == "open"
    saves.save(net, "game")
    assert not path.exists()
    assert (folder / "best/f.c").read_text() == "different C\n"
    assert judged == [("f", "good original"), ("f", "different C")]


def test_deleted_sources_reopen_functions_instead_of_being_resurrected(project):
    net, folder, _ = project
    (folder / "src").mkdir()
    path = folder / "src/f.c"
    path.write_text("good", encoding="utf-8")
    net.progress.sync("game", force=True)
    path.unlink()
    net.progress.sync("game", force=True)
    assert net._function("f", "game")["matched_source"] is None
    saves.save(net, "game")
    assert not path.exists()


def test_headers_rejudge_existing_matches(project):
    net, folder, judged = project
    (folder / "src").mkdir()
    (folder / "src/f.c").write_text("good", encoding="utf-8")
    net.progress.sync("game", force=True)
    (folder / "include/common.h").write_text("broken header", encoding="utf-8")
    net.progress.sync("game", force=True)
    assert net._function("f", "game")["status"] == "open"
    assert len(judged) == 2


def test_a_header_change_keeps_the_last_match_until_rejudging_can_run(project, monkeypatch):
    net, folder, _ = project
    with net.store.tx() as db:
        db.execute("UPDATE functions SET status='matched',matched_source='known match',best_source='known match',"
                   "best_score=0,matched_at=1 WHERE name='f'")
    net.progress.sync("game", force=True)
    (folder / "include/common.h").write_text("broken header", encoding="utf-8")

    def unavailable(*_args, **_kwargs):
        raise NetworkError("the compiler was cancelled")

    monkeypatch.setattr(net, "_saved_match_verdict", unavailable)
    with pytest.raises(NetworkError, match="Saved files are retained"):
        net.progress.sync("game", force=True)
    fn = net.store.one("SELECT * FROM functions WHERE name='f'")
    assert fn["status"] == "matched" and fn["matched_source"] == "known match"
    assert (folder / "src/f.c").read_text() == "known match\n"


def test_a_restart_reads_progress_before_writing_stale_database_sources(project):
    net, folder, judged = project
    (folder / "src").mkdir()
    (folder / "src/f.c").write_text("good contribution", encoding="utf-8")
    net.progress = Progress(net)
    net.project_row("game")
    assert judged == [("f", "good contribution")]
    assert net._function("f", "game")["matched_source"] == "good contribution"


def test_a_restart_publishes_a_newer_database_match_over_its_old_saved_snapshot(project):
    net, folder, _ = project
    agent, _ = net.local_agent("helper")
    net._record(net._function("f", "game"), agent, 0, "new database match", 1, matched=True)
    net.progress = Progress(net)
    net.progress.sync("game", force=True)
    assert (folder / "src/f.c").read_text() == "new database match\n"
    assert net._function("f", "game")["matched_source"] == "new database match"


def test_cleared_settings_and_deleted_notes_are_authoritative(project):
    net, folder, _ = project
    agent, _ = net.local_agent("helper")
    net.add_note(agent, "game", "old project note")
    net.progress.sync("game", force=True)
    assert len(saves.read_manifest(folder)["notes"]) == 1
    manifest(folder, instructions="", notes=[], compiler_ranges=[])
    net.progress.sync("game", force=True)
    assert net.instructions("game") == ""
    assert not net.store.all("SELECT * FROM notes")


def test_external_and_local_manifest_fields_merge_without_losing_global_notes(project):
    net, folder, _ = project
    agent, _ = net.local_agent("helper")
    net.add_note(agent, "game", "local note")
    data = json.loads((folder / saves.MANIFEST).read_text())
    data["instructions"] = "external instructions"
    data["notes"] = [{"function": None, "text": "external note", "by": "friend"}]
    (folder / saves.MANIFEST).write_text(json.dumps(data), encoding="utf-8")
    net.progress.sync("game", force=True)
    assert net.instructions("game") == "external instructions"
    notes = {row["text"] for row in net.store.all("SELECT text FROM notes")}
    assert notes == {"local note", "external note"}


def test_legacy_layout_without_status_does_not_rejudge_unchanged_matches(project):
    net, folder, judged = project
    (folder / "src").mkdir()
    (folder / "src/f.c").write_text("good source\n", encoding="utf-8")
    net.progress.sync("game", force=True)
    count = len(judged)
    data = json.loads((folder / saves.MANIFEST).read_text())
    data["saved_at"] = time.time() - 10
    for entry in data["layout"]:
        entry.pop("status", None)
    (folder / saves.MANIFEST).write_text(json.dumps(data), encoding="utf-8")
    with net.store.tx() as db:
        db.execute("DELETE FROM progress_state WHERE project_id=(SELECT id FROM projects WHERE slug='game')")
    net.progress = Progress(net)
    net.progress.sync("game", force=True)
    assert len(judged) == count
    assert net._function("f", "game")["status"] == "matched"


def test_first_legacy_save_keeps_a_database_match_newer_than_saved_at(project):
    net, folder, judged = project
    (folder / "src").mkdir()
    (folder / "src/g.c").write_text("good external contribution\n", encoding="utf-8")
    with net.store.tx() as db:
        db.execute("UPDATE functions SET status='matched',matched_source='newer match',matched_at=? WHERE name='f'",
                   (time.time(),))
        db.execute("DELETE FROM progress_state WHERE project_id=(SELECT id FROM projects WHERE slug='game')")
    net.progress = Progress(net)
    net.progress.sync("game", force=True)
    assert net._function("f", "game")["matched_source"] == "newer match"
    assert (folder / "src/f.c").read_text() == "newer match\n"
    assert net._function("g", "game")["matched_source"] == "good external contribution\n"
    assert judged == [("g", "good external contribution\n")]


def test_a_first_sync_keeps_a_newer_database_match_over_a_same_name_stale_file(project):
    """#101 review: the folder had an older src/f.c, so the newer database match was rejudged away."""
    net, folder, judged = project
    with net.store.tx() as db:
        db.execute("UPDATE functions SET status='matched',matched_source='good newer C',best_source='good newer C',"
                   "best_score=0,matched_at=200 WHERE name='f'")
        db.execute("UPDATE projects SET config=json_remove(config,'$.progress_revision') WHERE slug='game'")
        db.execute("DELETE FROM progress_state WHERE project_id=(SELECT id FROM projects WHERE slug='game')")
    (folder / "src").mkdir()
    (folder / "src/f.c").write_text("good stale C\n", encoding="utf-8")
    manifest(folder, saved_at=100, revision=0)
    net.progress = Progress(net)
    net.progress.sync("game", force=True)
    fn = net._function("f", "game")
    assert fn["matched_source"] == "good newer C"
    assert fn["best_source"] == "good newer C"
    assert (folder / "src/f.c").read_text() == "good newer C\n"
    assert judged == []  # the folder's older file was not applied or judged


def test_a_manifest_records_when_it_was_saved_and_a_raising_revision(project):
    net, folder, _ = project
    first = json.loads((folder / saves.MANIFEST).read_text())
    assert isinstance(first.get("saved_at"), (int, float))
    assert first.get("revision", 0) >= 1
    with net.store.tx() as db:
        db.execute("UPDATE functions SET status='matched',matched_source='good C',best_source='good C',"
                   "best_score=0,matched_at=? WHERE name='f'", (time.time(),))
    net.progress.sync("game", force=True)
    second = json.loads((folder / saves.MANIFEST).read_text())
    assert second["revision"] > first["revision"]
    assert second["saved_at"] >= first["saved_at"]
    saves.save(net, "game")
    third = json.loads((folder / saves.MANIFEST).read_text())
    assert third["revision"] > second["revision"] and third["saved_at"] >= second["saved_at"]


def test_a_first_sync_uses_the_revision_to_keep_a_match_over_an_older_folder(project):
    net, folder, judged = project
    net._update_cfg("game", lambda cfg: cfg.__setitem__("progress_revision", 5))
    with net.store.tx() as db:
        db.execute("UPDATE functions SET status='matched',matched_source='good db match',best_source='good db match',"
                   "best_score=0,matched_at=1 WHERE name='f'")
        db.execute("DELETE FROM progress_state WHERE project_id=(SELECT id FROM projects WHERE slug='game')")
    (folder / "src").mkdir()
    (folder / "src/f.c").write_text("good old file\n", encoding="utf-8")
    manifest(folder, saved_at=time.time(), revision=3)
    net.progress = Progress(net)
    net.progress.sync("game", force=True)
    assert net._function("f", "game")["matched_source"] == "good db match"
    assert (folder / "src/f.c").read_text() == "good db match\n"
    assert judged == []


def test_an_old_manifest_without_a_revision_still_syncs(project):
    net, folder, _ = project
    data = json.loads((folder / saves.MANIFEST).read_text())
    data.pop("revision", None)
    (folder / saves.MANIFEST).write_text(json.dumps(data), encoding="utf-8")
    manifest(folder, instructions="from an older save")
    net.progress.sync("game", force=True)
    assert net.instructions("game") == "from an older save"


def test_a_first_sync_keeps_database_settings_and_notes(project):
    """The first sync upgrades the manifest in one write without dropping work only the database has."""
    net, folder, _ = project
    with net.store.tx() as db:
        db.execute("UPDATE projects SET config=json_set(config,'$.instructions','local instructions') WHERE slug='game'")
        db.execute("INSERT INTO notes(project_id,text,created_at) VALUES((SELECT id FROM projects WHERE slug='game'),"
                   "'local note',0)")
        db.execute("DELETE FROM progress_state WHERE project_id=(SELECT id FROM projects WHERE slug='game')")
    net.progress = Progress(net)
    net.progress.sync("game", force=True)
    assert net.instructions("game") == "local instructions"
    assert [row["text"] for row in net.store.all("SELECT text FROM notes")] == ["local note"]
    assert json.loads((folder / saves.MANIFEST).read_text())["revision"] >= 1


def test_an_invalid_merged_rename_does_not_write_the_manifest(project):
    net, folder, _ = project
    (folder / "src").mkdir()
    (folder / "src/f.c").write_text("good code", encoding="utf-8")
    with net.store.tx() as db:
        db.execute("UPDATE projects SET config=json_set(config,'$.instructions','local instructions') WHERE slug='game'")
    data = json.loads((folder / saves.MANIFEST).read_text())
    data["layout"][0]["name"] = "renamed"
    path = folder / saves.MANIFEST
    path.write_text(json.dumps(data), encoding="utf-8")
    before = path.read_bytes()
    with pytest.raises(NetworkError):
        net.progress.sync("game", force=True)
    assert path.read_bytes() == before


@pytest.mark.parametrize("first_sync", [False, True])
def test_a_database_rename_reconciles_a_saved_source_edit(project, first_sync):
    from decompnet.app.function_names import record

    net, folder, judged = project
    with net.store.tx() as db:
        db.execute("UPDATE functions SET status='matched',matched_source='int f(void) { return 1; } /* good */' "
                   "WHERE name='f'")
    net.progress.sync("game", force=True)
    old = folder / "src/f.c"
    old.write_text('int f(void) { return 2; } /* good f */\n')
    with net.store.tx() as db:
        fid = db.execute("SELECT id FROM functions WHERE name='f'").fetchone()["id"]
        db.execute("UPDATE functions SET name='renamed',matched_source='int renamed(void) { return 1; } /* good */' "
                   "WHERE id=?", (fid,))
        record(db, fid, "f", "renamed")
        if first_sync:
            db.execute("DELETE FROM progress_state")
    if first_sync:
        net.progress = Progress(net)
    net.progress.sync("game", force=True)
    layout = json.loads((folder / saves.MANIFEST).read_text())["layout"]
    assert {entry["name"] for entry in layout} == {"renamed", "g"}
    assert not old.exists()
    edited = 'int renamed(void) { return 2; } /* good f */\n'
    assert (folder / "src/renamed.c").read_text() == edited
    assert ("renamed", edited) in judged
    assert net._function("renamed", "game")["status"] == "matched"
    assert not net.progress.sync("game", force=True)


def test_a_failed_edited_match_keeps_the_last_match_as_a_best_backup(project):
    net, folder, _ = project
    with net.store.tx() as db:
        db.execute("UPDATE functions SET status='matched',matched_source='known match',matched_at=1 WHERE name='f'")
    net.progress.sync("game", force=True)
    path = folder / "src/f.c"
    path.write_text("compile error", encoding="utf-8")
    net.progress.sync("game", force=True)
    fn = net._function("f", "game")
    assert fn["status"] == "open" and fn["best_source"] == "known match"
    assert path.read_text() == "compile error"


def test_local_work_without_events_is_written_and_unrelated_files_survive(project):
    net, folder, _ = project
    (folder / "src").mkdir()
    extra = folder / "src/contributor.txt"
    extra.write_text("keep")
    (folder / ".git").mkdir()
    (folder / ".git/config").write_text("git metadata")
    with net.store.tx() as db:
        db.execute("UPDATE functions SET best_source='new attempt',best_score=10 WHERE name='f'")
    assert saves.Autosave(net).run_once() == ["game"]
    assert (folder / "best/f.c").read_text() == "new attempt\n"
    assert extra.read_text() == "keep"
    assert (folder / ".git/config").read_text() == "git metadata"
    before = (folder / saves.MANIFEST).stat().st_mtime_ns
    assert saves.Autosave(net).run_once() == []
    assert (folder / saves.MANIFEST).stat().st_mtime_ns == before


@pytest.mark.parametrize("bad", ["conflict", "json", "deleted"])
def test_unresolved_git_operations_do_not_overwrite_progress(project, bad):
    net, folder, _ = project
    path = folder / saves.MANIFEST
    if bad == "deleted":
        path.unlink()
    else:
        path.write_text("<<<<<<< HEAD\n=======\n>>>>>>> branch" if bad == "conflict" else "{bad")
    before = path.read_bytes() if path.exists() else None
    with pytest.raises(NetworkError):
        net.progress.sync("game", force=True)
    assert (path.read_bytes() if path.exists() else None) == before


@pytest.mark.parametrize("field,value", [
    ("symbols", [{"name": "bad-name", "address": 4, "size": 1, "kind": "func"}]),
    ("notes", [{"function": None, "text": 1, "by": "friend"}]),
    ("knowledge", [False]),
])
def test_malformed_manifest_metadata_is_rejected_before_applying(project, field, value):
    net, folder, _ = project
    manifest(folder, **{field: value})
    path = folder / saves.MANIFEST
    before = path.read_bytes()
    with pytest.raises(NetworkError, match="Fix progress/decompdecomp.json"):
        net.progress.sync("game", force=True)
    assert path.read_bytes() == before


def test_a_failed_sync_waits_for_a_change_before_reads_and_the_autosave_try_it_again(project, monkeypatch):
    """Two projects whose game file was gone failed their sync on every read and every autosave pass: 1-2 s each,
    every second, and the project list took 11 s. Reads and the autosave try again when the folder or the database
    changed, or after RETRY_FAILED_SECONDS; a user's action (a forced sync) always does."""
    net, folder, _ = project
    tries = []

    def gone(*args):
        tries.append(args[1])
        raise FileNotFoundError("game.rom")

    monkeypatch.setattr(net, "attempt", gone)
    (folder / "src").mkdir()
    (folder / "src/f.c").write_text("good C", encoding="utf-8")
    with pytest.raises(NetworkError):
        net.progress.sync("game", force=True)
    assert tries == ["f"]
    for _ in range(3):
        assert saves.Autosave(net).run_once() == []
        assert "Could not read or write progress" in net.summary("game")["progress_error"]
    assert tries == ["f"]
    with pytest.raises(NetworkError):
        net.progress.sync("game", force=True)  # Check again, an edit through the app, a compile
    assert tries == ["f", "f"]
    (folder / "src/f.c").write_text("good C, edited", encoding="utf-8")
    saves.Autosave(net).run_once()
    assert tries == ["f", "f", "f"]
    # and a minute later, however often it was read meanwhile (its game file may be back)
    clock = [time.monotonic()]
    monkeypatch.setattr("decompnet.app.progress.time", SimpleNamespace(monotonic=lambda: clock[0], time=time.time))
    for _ in range(3):
        clock[0] += 25
        saves.Autosave(net).run_once()
    assert tries == ["f", "f", "f", "f"]
    saves.Autosave(net).run_once()
    assert tries == ["f", "f", "f", "f"]


def test_a_folder_an_older_version_wrote_opens_its_header_rebuilt_and_its_leftovers_set_aside(project):
    """#167: a PS2 project's folder from before the folder was read back stopped opening. Its include/ had no header
    the manifest named, and src/ and best/ kept thousands of functions' files under the game's symbol names, which
    the layout no longer had. The header is written again from the project; the leftovers move to unlisted/, kept."""
    net, folder, judged = project
    header = json.loads((folder / saves.MANIFEST).read_text())["headers"][""]
    (folder / "include" / header).unlink()
    for name in ("src/AddPlay__9VIHSpriteiR7VIScene.c", "best/AbortOpen__9VIObjFile.c"):
        (folder / name).parent.mkdir(exist_ok=True)
        (folder / name).write_text("a draft under an old name", encoding="utf-8")
    (folder / "src/f.c").write_text("good C", encoding="utf-8")
    net.progress.sync("game", force=True)  # (it opens: no "Fix progress/decompdecomp.json")
    assert (folder / "include" / header).read_text() == net._context(net.project_row("game")["id"])["header"]
    assert (folder / "unlisted/src/AddPlay__9VIHSpriteiR7VIScene.c").read_text() == "a draft under an old name"
    assert (folder / "unlisted/best/AbortOpen__9VIObjFile.c").exists()
    assert not (folder / "src/AddPlay__9VIHSpriteiR7VIScene.c").exists()
    assert judged == [("f", "good C")] and net._function("f", "game")["status"] == "matched"
    assert not net.progress.sync("game", force=True)


def test_the_autosave_logs_a_failing_sync_once_not_every_second(project, monkeypatch, caplog):
    """#167: a project whose folder was rejected logged the same traceback once a second, 211 times in minutes."""
    net, folder, _ = project
    monkeypatch.setattr(net, "attempt", lambda *args: (_ for _ in ()).throw(FileNotFoundError("game.rom")))
    (folder / "src").mkdir(exist_ok=True)
    (folder / "src/f.c").write_text("good C", encoding="utf-8")
    with caplog.at_level("ERROR", logger=saves.log.name):
        for _ in range(4):
            saves.Autosave(net).run_once()
    assert sum("Progress sync failed for game" in r.getMessage() for r in caplog.records) == 1


def test_unchanged_progress_sync_skips_rendering(project, monkeypatch):
    net, _, _ = project
    monkeypatch.setattr(saves, "_render", lambda *args, **kwargs: pytest.fail("rendered an unchanged project"))
    assert not net.progress.sync("game", force=True)


def test_removing_and_reusing_a_project_id_drops_its_saved_sync_baseline(project, tmp_path):
    net, _, _ = project
    old_id = net._project("game")["id"]
    assert net.store.one("SELECT 1 FROM progress_state WHERE project_id=?", old_id)
    assert net.remove_project("game") == 2
    root = tmp_path / "replacement"
    root.mkdir()
    with net.store.tx() as db:
        project_id = db.execute("INSERT INTO projects(slug,name,root,config) VALUES('game','Replacement',?,?)",
                                (str(root), json.dumps({"kind": "rom", "platform": "n64",
                                                        "rom": {"sha1": "demo"}}))).lastrowid
        db.execute("INSERT INTO context_versions(project_id,version,header,created_at,unit) VALUES(?,1,'',0,'')",
                   (project_id,))
        db.execute("INSERT INTO functions(project_id,name,vram,size,n_insns,status,unit) "
                   "VALUES(?,'new_function',4096,4,1,'open','')", (project_id,))
    assert project_id == old_id
    net.progress.sync("game", force=True)
    assert (root / "progress" / saves.MANIFEST).exists()


def test_restoring_the_same_linked_save_returns_fresh_counts_when_sync_is_a_noop(project, monkeypatch):
    net, folder, _ = project
    with net.store.tx() as db:
        db.execute("UPDATE functions SET status='matched',matched_source='known match',best_source='known match',"
                   "best_score=0 WHERE name='f'")
        db.execute("UPDATE functions SET best_source='best attempt',best_score=10 WHERE name='g'")
    net.progress.sync("game", force=True)
    console = SimpleNamespace(read_game=lambda *args: SimpleNamespace(info={"sha1": "demo"}))
    monkeypatch.setattr(saves.consoles, "identify", lambda _: console)
    monkeypatch.setattr(net, "import_rom", lambda *args, **kwargs: "game")
    result = saves.restore(net, str(folder), Path("unused-own-game.bin"), log=lambda *_: None)
    assert result == {"slug": "game", "matched": 1, "best": 1, "lost": []}
    assert net.progress.results.get("game") is None


def test_a_set_aside_function_comes_back_through_save_and_restore(project, tmp_path, monkeypatch):
    """The saved layout marks it asm before _apply runs; its reason must still be restored with it."""
    net, folder, _ = project
    net.set_aside_by_you("g", "game", "hand-written")
    saves.save(net, "game")
    saved = json.loads((folder / saves.MANIFEST).read_text())
    assert saved["set_aside"] and saved["set_aside"][0]["asm_code"].endswith("hand-written")

    work = tmp_path / "fresh"
    work.mkdir()
    fresh = RomNetwork(work / "app.db", work)
    console = SimpleNamespace(read_game=lambda *args: SimpleNamespace(info={"sha1": "demo"}))
    monkeypatch.setattr(saves.consoles, "identify", lambda _: console)

    def import_game(*_args, **_kwargs):
        config = {"kind": "rom", "platform": "n64", "rom": {"sha1": "demo"}}
        with fresh.store.tx() as db:
            pid = db.execute("INSERT INTO projects(slug,name,root,config) VALUES('game','Game',?,?)",
                             (str(work / "game"), json.dumps(config))).lastrowid
            db.execute("INSERT INTO context_versions(project_id,version,header,created_at,unit) "
                       "VALUES(?,1,'',0,'')", (pid,))
            for name, address in (("f", 4096), ("g", 4100)):
                db.execute("INSERT INTO functions(project_id,name,vram,size,n_insns,status,unit) "
                           "VALUES(?,?,?,4,1,'open','')", (pid, name, address))
        return "game"

    monkeypatch.setattr(fresh, "import_rom", import_game)
    monkeypatch.setattr(fresh, "apply_remote_layout", lambda *args: None)
    out = saves.restore(fresh, str(folder), Path("unused-own-game.bin"), log=lambda *_: None)
    row = fresh._function("g", out["slug"])
    assert row["status"] == "asm"
    assert "hand-written" in json.loads(row["meta"])["asm_code"]


def test_restore_waiting_for_project_lock_does_not_hold_the_registry_lock(project, monkeypatch):
    net, folder, _ = project
    console = SimpleNamespace(read_game=lambda *args: SimpleNamespace(info={"sha1": "demo"}))
    monkeypatch.setattr(saves.consoles, "identify", lambda _: console)
    def import_with_rebuild(*_args, **_kwargs):
        with net.progress.rebuilding("game"):
            pass
        return "game"

    monkeypatch.setattr(net, "import_rom", import_with_rebuild)
    original = net.progress._project_lock
    requested = threading.Event()
    acquired_registry = threading.Event()
    errors = []

    def observed_lock(slug):
        if threading.current_thread().name == "restore-probe":
            requested.set()
        return original(slug)

    monkeypatch.setattr(net.progress, "_project_lock", observed_lock)
    project_lock = original("game")

    def restore():
        try:
            saves.restore(net, str(folder), Path("unused-own-game.bin"), log=lambda *_: None)
        except Exception as error:  # returned to the main test thread for assertion
            errors.append(error)

    def probe_registry_lock():
        with net.progress.lock:
            acquired_registry.set()

    project_lock.acquire()
    worker = threading.Thread(target=restore, name="restore-probe")
    probe = threading.Thread(target=probe_registry_lock, name="registry-lock-probe")
    worker.start()
    try:
        assert requested.wait(5)
        probe.start()
        registry_was_available = acquired_registry.wait(1)
    finally:
        project_lock.release()
    worker.join(timeout=5)
    if probe.ident is not None:
        probe.join(timeout=5)
    assert registry_was_available
    assert not worker.is_alive() and (probe.ident is None or not probe.is_alive())
    assert not errors


def test_restore_rejects_instructions_only_existing_project_work(project, tmp_path, monkeypatch):
    net, folder, _ = project
    stale = tmp_path / "stale-save"
    shutil.copytree(folder, stale)
    net.set_instructions("game", "new local instructions")
    console = SimpleNamespace(read_game=lambda *args: SimpleNamespace(info={"sha1": "demo"}))
    monkeypatch.setattr(saves.consoles, "identify", lambda _: console)
    monkeypatch.setattr(net, "import_rom", lambda *args, **kwargs: pytest.fail("imported over existing work"))
    with pytest.raises(NetworkError, match="already open"):
        saves.restore(net, str(stale), Path("unused-own-game.bin"), log=lambda *_: None)
    assert net.instructions("game") == "new local instructions"


def test_an_opened_checkout_remains_the_live_folder(project, tmp_path):
    net, folder, _ = project
    checkout = tmp_path / "checkout"
    shutil.copytree(folder, checkout)
    net._update_cfg("game", lambda cfg: cfg.__setitem__("progress_folder", str(checkout)))
    net.progress.disk.pop("game", None)
    net.progress.sync("game", force=True)
    manifest(checkout, instructions="from PR")
    net.progress.sync("game", force=True)
    assert saves.default_folder(net, "game") == Path(checkout)
    assert net.instructions("game") == "from PR"


def test_a_pull_keeps_an_independent_agents_unsaved_work(project):
    net, folder, _ = project
    with net.store.tx() as db:
        db.execute("UPDATE functions SET best_source='local attempt',best_score=10 WHERE name='g'")
    (folder / "src").mkdir()
    (folder / "src/f.c").write_text("good PR", encoding="utf-8")
    net.progress.sync("game", force=True)
    assert (folder / "best/g.c").read_text() == "local attempt\n"
    assert net._function("g", "game")["best_source"] == "local attempt\n"


def test_a_compile_started_before_a_pull_cannot_overwrite_it(project):
    net, folder, _ = project
    with pytest.raises(NetworkError, match="changed while this attempt compiled"):
        with net.progress.judging("game"):
            (folder / "src").mkdir()
            (folder / "src/f.c").write_text("good PR", encoding="utf-8")
            worker = threading.Thread(target=lambda: net.progress.sync("game", force=True))
            worker.start()
            worker.join(timeout=5)
            assert not worker.is_alive()
            agent, _ = net.local_agent("helper")
            net._record(net._function("f", "game"), agent, 0, "stale source", 1, matched=True)
    assert net._function("f", "game")["matched_source"] == "good PR"


@pytest.mark.parametrize("worker", ["autopilot", "permuter"])
def test_background_compile_discards_results_if_progress_changes(worker, project, monkeypatch):
    net, folder, _ = project
    from decompnet.scoring import DiffResult

    # The permuter now captures a complete compiler profile before invoking the stub.
    net._update_cfg("game", lambda cfg: cfg.update(compiler={"toolchain": "gcc-2.7.2-kmc", "flags": []}))
    proj = net.project_row("game")
    fn = net._function("f", "game")
    agent, _ = net.local_agent(worker)

    def compile_with_pull(*_args):
        (folder / "include/common.h").write_text("typedef int AddedType;", encoding="utf-8")
        net.progress.sync("game", force=True)
        return SimpleNamespace(ok=True, obj=b"stub compiled bytes", log="")

    monkeypatch.setattr(net, "_compile", compile_with_pull)
    monkeypatch.setattr(net, "_evaluate", lambda *_: (object(), None, []))
    monkeypatch.setattr(net, "_target_obj", lambda *_: SimpleNamespace(cpu="mips"))
    # The fake compiler objects have no instructions; this test exercises the
    # stale-progress recorder guard after scoring, not diagnostic disassembly.
    monkeypatch.setattr("decompnet.scoring.disassemble", lambda *_: [])
    monkeypatch.setattr("decompnet.scoring.diff", lambda *_: DiffResult(1, 1, [], False))
    if worker == "autopilot":
        from decompnet.app.engine import autopilot

        monkeypatch.setattr(net, "_seed_for", lambda *_: None)
        monkeypatch.setattr(net, "_draft_plan", lambda *_args, **_kwargs: (None, "gcc", None))
        monkeypatch.setattr(net, "_asm_text", lambda *_: "asm")
        monkeypatch.setattr(autopilot.seeds, "generate_from_asm", lambda *_args, **_kwargs: "draft")
        monkeypatch.setattr(autopilot, "compiler_for", lambda *_: {"flags": []})
        with pytest.raises(NetworkError, match="changed while this attempt compiled"):
            net._autopilot_one(agent, proj, fn["id"])
    else:
        with pytest.raises(NetworkError, match="changed while this attempt compiled"):
            net.permuter._score(agent, proj, fn, "draft", 10, None)


def test_saved_draft_edit_and_deletion_keep_the_last_scored_candidate(project):
    net, folder, judged = project
    (folder / "best").mkdir()
    path = folder / "best/f.c"
    path.write_text("first attempt", encoding="utf-8")
    net.progress.sync("game", force=True)
    before = net._function("f", "game")
    path.write_text("compile error", encoding="utf-8")
    net.progress.sync("game", force=True)
    assert judged[-1] == ("f", "compile error")
    assert path.read_text().strip() == "first attempt"
    path.unlink()
    net.progress.sync("game", force=True)
    current = net._function("f", "game")
    assert [current[key] for key in ("best_source", "best_score", "best_agent_id")] == [
        before[key] for key in ("best_source", "best_score", "best_agent_id")]
    assert path.read_text().strip() == "first attempt"
    assert not net.progress.sync("game", force=True)


def test_an_uninstalled_compiler_does_not_clear_existing_work(project, monkeypatch):
    net, folder, _ = project
    with net.store.tx() as db:
        db.execute("UPDATE functions SET matched_source='good old',status='matched' WHERE name='f'")
    net.progress.sync("game", force=True)
    manifest(folder, compiler={"toolchain": "gcc-2.7.2-kmc"})
    monkeypatch.setattr("decompnet.app.progress.toolchains.installed", lambda _: None)
    with pytest.raises(NetworkError, match="gcc-2.7.2-kmc"):
        net.progress.sync("game", force=True)
    assert net.store.one("SELECT matched_source FROM functions WHERE name='f'")["matched_source"] == "good old"


def test_an_uninstalled_compiler_is_only_needed_for_code_to_judge(project, monkeypatch):
    net, folder, _ = project
    manifest(folder, compiler={"toolchain": "gcc-2.7.2-kmc"}, notes=[])
    monkeypatch.setattr("decompnet.app.progress.toolchains.installed", lambda _: None)
    net.progress.sync("game", force=True)  # a settings-only change: nothing is compiled
    assert net._function("f", "game")["status"] == "open"


def test_a_project_compiler_replaces_an_unknown_folders_choice(project, monkeypatch):
    """A save from another tool names a compiler decompdecomp can't install; the project's own Settings are the
    compiler the user already picked, so its saved code is judged with it and the folder is corrected."""
    net, folder, judged = project
    net._update_cfg("game", lambda cfg: cfg.__setitem__("compiler", {"toolchain": "gcc-2.7.2-kmc", "flags": []}))
    manifest(folder, compiler={"toolchain": "a-tool-this-app-does-not-have", "flags": []})
    monkeypatch.setattr("decompnet.app.progress.toolchains.installed",
                        lambda tid: {"installed": True} if tid == "gcc-2.7.2-kmc" else None)
    (folder / "src").mkdir(exist_ok=True)
    (folder / "src/f.c").write_text("good with the project compiler", encoding="utf-8")
    assert net.progress.sync("game", force=True)
    assert json.loads((folder / saves.MANIFEST).read_text())["compiler"]["toolchain"] == "gcc-2.7.2-kmc"
    assert ("f", "good with the project compiler") in judged


@pytest.mark.parametrize("remote", [False, True])
def test_opening_a_save_keeps_its_checkout_connected(project, tmp_path, monkeypatch, remote):
    net, folder, _ = project
    checkout = tmp_path / "checkout"
    shutil.copytree(folder, checkout)
    (checkout / ".git").mkdir()
    (checkout / ".git/config").write_text("original repository")
    (checkout / "src").mkdir()
    (checkout / "src/f.c").write_text("good contribution", encoding="utf-8")
    console = SimpleNamespace(read_game=lambda *args: SimpleNamespace(info={"sha1": "demo"}))
    monkeypatch.setattr(saves.consoles, "identify", lambda _: console)
    monkeypatch.setattr(saves, "fetch", lambda *args: checkout)
    source = "https://example.org/progress.git" if remote else str(checkout)
    if remote:
        net = RomNetwork(tmp_path / "remote.db", tmp_path)
        root = tmp_path / "remote-game"
        root.mkdir()
        monkeypatch.setattr(net, "apply_remote_layout", lambda *args: None)

        def import_remote(*_args, **_kwargs):
            config = {"kind": "rom", "platform": "n64", "rom": {"sha1": "demo"}}
            with net.store.tx() as db:
                pid = db.execute("INSERT INTO projects(slug,name,root,config) VALUES('game','Game',?,?)",
                                 (str(root), json.dumps(config))).lastrowid
                db.execute("INSERT INTO context_versions(project_id,version,header,created_at,unit) "
                           "VALUES(?,1,'',0,'')", (pid,))
                for name, address in (("f", 4096), ("g", 4100)):
                    db.execute("INSERT INTO functions(project_id,name,vram,size,n_insns,status,unit) "
                               "VALUES(?,?,?,4,1,'open','')", (pid, name, address))
            return "game"

        def attempt(_agent, name, body, _slug):
            with net.store.tx() as db:
                db.execute("UPDATE functions SET status='matched',matched_source=?,best_source=?,best_score=0 "
                           "WHERE name=?", (body, body, name))
            return {"matched": True}

        monkeypatch.setattr(net, "import_rom", import_remote)
        monkeypatch.setattr(net, "attempt", attempt)
    else:
        net._update_cfg("game", lambda cfg: cfg.__setitem__("progress_folder", str(checkout)))
        monkeypatch.setattr(net, "import_rom", lambda *args, **kwargs: "game")
    result = saves.restore(net, source, tmp_path / "own-game", log=lambda _: None)
    assert result == {"slug": "game", "matched": 1, "best": 0, "lost": []}
    live = saves.default_folder(net, "game")
    assert live == (root / "progress" if remote else checkout)
    assert (live / ".git/config").read_text() == "original repository"
    manifest(live, instructions="next pull")
    net.progress.sync("game", force=True)
    assert net.instructions("game") == "next pull"


def test_an_unchanged_match_does_not_need_recompiling_after_restart(project):
    net, folder, judged = project
    (folder / "src").mkdir()
    (folder / "src/f.c").write_text("good\n", encoding="utf-8")
    net.progress.sync("game", force=True)
    net.progress = Progress(net)
    net.progress.sync("game", force=True)
    assert judged == [("f", "good\n")]


def test_an_old_full_snapshot_baseline_is_converted_to_per_file_hashes(project):
    """A database from before the baseline kept hashes keeps working, and stops storing two full copies."""
    net, folder, _ = project
    pid = net.store.one("SELECT id FROM projects WHERE slug='game'")["id"]
    files = _read(folder)
    with net.store.tx() as db:
        db.execute("UPDATE progress_state SET format=1,disk=?,projected=? WHERE project_id=?",
                   (json.dumps(files), json.dumps(files), pid))
    net.progress = Progress(net)
    assert not net.progress.sync("game", force=True)
    row = net.store.one("SELECT format,disk,projected FROM progress_state WHERE project_id=?", pid)
    assert row["format"] == 2 and row["disk"] == "{}" and row["projected"] == "{}"
    assert net.store.all("SELECT 1 FROM progress_files WHERE project_id=? AND side='projected'", pid)
    with net.store.tx() as db:
        db.execute("UPDATE functions SET best_source='new attempt',best_score=10 WHERE project_id=? AND name='f'",
                   (pid,))
    assert net.progress.sync("game", force=True)
    assert (folder / "best/f.c").read_text(encoding="utf-8") == "new attempt\n"


def test_dirty_triggers_never_fail_writes_for_rows_left_by_a_removed_project(tmp_path):
    """A database with a removed project's functions left in it (same id reused later) must still open and write."""
    database = tmp_path / "app.db"
    net = RomNetwork(database, tmp_path)
    with net.store.tx() as db:
        db.execute("INSERT INTO functions(project_id,name,vram,size,n_insns,status,unit,matched_source) "
                   "VALUES(999,'orphan',4096,4,1,'matched','','orphan C')")
        db.execute("UPDATE functions SET matched_source='changed' WHERE project_id=999")
        db.execute("INSERT INTO notes(project_id,text,created_at) VALUES(999,'orphan note',0)")
        db.execute("INSERT INTO context_versions(project_id,version,header,created_at,unit) VALUES(999,1,'',0,'')")
        db.execute("INSERT INTO symbols(project_id,name,address,size,kind) VALUES(999,'orphan',4096,4,'func')")
        db.execute("INSERT INTO knowledge(project_id,text,status,created_at) VALUES(999,'orphan knowledge','accepted',0)")
        db.execute("UPDATE notes SET text='changed' WHERE project_id=999")
        db.execute("UPDATE context_versions SET header='changed' WHERE project_id=999")
        db.execute("UPDATE symbols SET name='changed' WHERE project_id=999")
        db.execute("UPDATE knowledge SET status='accepted' WHERE project_id=999")
        db.execute("DELETE FROM notes WHERE project_id=999")
        db.execute("DELETE FROM context_versions WHERE project_id=999")
        db.execute("DELETE FROM knowledge WHERE project_id=999")
    assert net.store.one("SELECT 1 FROM progress_dirty WHERE project_id=999") is None
    net.store.conn.close()

    reopened = RomNetwork(database, tmp_path)  # opening removes the leftover symbols; the triggers must not fail it
    assert reopened.store.one("SELECT name FROM functions WHERE project_id=999")["name"] == "orphan"
    with reopened.store.tx() as db:
        db.execute("UPDATE functions SET matched_source='again' WHERE project_id=999")
        db.execute("INSERT INTO symbols(project_id,name,address,size,kind) VALUES(999,'orphan',4096,4,'func')")
        db.execute("DELETE FROM functions WHERE project_id=999")
        fork = db.execute("INSERT INTO projects(slug,name,root,config) VALUES('fork','Fork',?,?)",
                          (str(tmp_path / "fork"), json.dumps({"kind": "fork"}))).lastrowid
        db.execute("INSERT INTO functions(project_id,name,unit) VALUES(?,'fork_function','')", (fork,))
    assert reopened.store.one("SELECT 1 FROM progress_dirty WHERE project_id=999") is None
    assert reopened.store.one("SELECT 1 FROM progress_dirty WHERE project_id=?", fork) is None


def test_saving_preserves_source_line_numbers(project):
    net, folder, _ = project
    source = "\n\nint f(void) { return __LINE__; }\n\n"
    with net.store.tx() as db:
        db.execute("UPDATE functions SET matched_source=?,status='matched' WHERE name='f'", (source,))
    saves.save(net, "game")
    assert (folder / "src/f.c").read_text() == source


def test_saving_to_a_chosen_folder_ignores_a_broken_default_folder(project, tmp_path):
    """#101 review: "Save now" elsewhere must still rescue the work when progress/decompdecomp.json has conflicts."""
    net, folder, _ = project
    with net.store.tx() as db:
        db.execute("UPDATE functions SET status='matched',matched_source='good saved C',best_source='good saved C',"
                   "best_score=0 WHERE name='f'")
    (folder / saves.MANIFEST).write_text("<<<<<<< HEAD\n=======\n>>>>>>> branch\n", encoding="utf-8")
    chosen = tmp_path / "chosen"
    result = saves.save(net, "game", chosen)
    assert result["folder"] == str(chosen) and result["matched"] == 1
    assert (chosen / "src/f.c").read_text() == "good saved C\n"
    assert "f" in json.loads((chosen / saves.MANIFEST).read_text())["functions"]
    assert "<<<<<<<" in (folder / saves.MANIFEST).read_text()


def test_sync_refuses_to_write_through_a_linked_progress_file(project, tmp_path):
    net, folder, _ = project
    for name in ("README.md", saves.save_readme.CARD):
        outside = tmp_path / f"outside-{name}"
        outside.write_text("outside", encoding="utf-8")
        path = folder / name
        path.unlink()
        try:
            path.symlink_to(outside)
        except OSError as error:
            pytest.skip(f"symlinks are unavailable: {error}")
    with net.store.tx() as db:
        db.execute("UPDATE functions SET best_source='new attempt',best_score=10 WHERE name='f'")
    with pytest.raises(NetworkError, match="symbolic links"):
        net.progress.sync("game", force=True)
    assert all((tmp_path / f"outside-{name}").read_text() == "outside"
               for name in ("README.md", saves.save_readme.CARD))


def test_sync_refuses_a_default_progress_folder_that_is_a_link_elsewhere(project, tmp_path):
    net, folder, _ = project
    outside = tmp_path / "elsewhere"
    shutil.copytree(folder, outside)
    shutil.rmtree(folder)
    try:
        folder.symlink_to(outside, target_is_directory=True)
    except OSError as error:
        pytest.skip(f"symlinks are unavailable: {error}")
    readme = (outside / "README.md").read_text()
    with net.store.tx() as db:
        db.execute("UPDATE functions SET best_source='new attempt',best_score=10 WHERE name='f'")
    with pytest.raises(NetworkError, match="symbolic link"):
        net.progress.sync("game", force=True)
    assert not (outside / "best/f.c").exists()
    assert (outside / "README.md").read_text() == readme  # the render never wrote through the link either


def test_a_progress_folder_the_user_chose_may_be_a_link(project, tmp_path):
    net, folder, _ = project
    outside = tmp_path / "elsewhere"
    shutil.copytree(folder, outside)
    shutil.rmtree(folder)
    try:
        folder.symlink_to(outside, target_is_directory=True)
    except OSError as error:
        pytest.skip(f"symlinks are unavailable: {error}")
    net._update_cfg("game", lambda cfg: cfg.__setitem__("progress_folder", str(folder)))
    with net.store.tx() as db:
        db.execute("UPDATE functions SET best_source='new attempt',best_score=10 WHERE name='f'")
    net.progress.sync("game", force=True)
    assert (outside / "best/f.c").read_text() == "new attempt\n"
    saves.save(net, "game")  # Save now writes the manifest through the configured link too
    assert (outside / saves.MANIFEST).exists()


def test_switching_branches_can_undo_a_function_split(project):
    net, folder, _ = project
    with net.store.tx() as db:
        for name, address in (("f", 4096), ("g", 4100)):
            function = split.RomFunction(name, address, address - 4096, "", [
                split.AsmLine(address - 4096, address, 0x24020001, "addiu", "$v0, $zero, 1")], Path("unused.s"))
            db.execute("UPDATE functions SET asm=? WHERE name=?", (net._asm_source(function), name))
    manifest(folder, layout=[{"name": "f", "vram": 4096, "size": 8}])
    net.progress.sync("game", force=True)
    assert net._function("f", "game")["size"] == 8
    assert not net.store.one("SELECT 1 FROM functions WHERE name='g'")


def _overlay_project(tmp_path):
    net = RomNetwork(tmp_path / "app.db", tmp_path)
    cfg = {"kind": "rom", "platform": "ps", "rom": {"sha1": "demo"}}
    with net.store.tx() as db:
        pid = db.execute("INSERT INTO projects(slug,name,root,config) VALUES('game','Game',?,?)",
                         (str(tmp_path / "game"), json.dumps(cfg))).lastrowid
        db.execute("INSERT INTO context_versions(project_id,version,header,created_at,unit) VALUES(?,1,'',0,'')",
                   (pid,))
        for name, unit in (("stage_a_func_80001000", "ovl_stage_a"),
                           ("stage_b_func_80001000", "ovl_stage_b")):
            db.execute("INSERT INTO functions(project_id,name,vram,size,n_insns,status,unit,matched_source,"
                       "best_source,best_score,matched_at) VALUES(?,?,4096,8,2,'matched',?,?,?,0,1)",
                       (pid, name, unit, f"int {name}(void) {{ return 1; }}", f"int {name}(void) {{ return 1; }}"))
    net.attempt = lambda *args: pytest.fail("a matching overlay function was judged again")
    return net, pid


def test_two_overlays_at_one_address_keep_their_rows_and_matches_on_the_first_sync(tmp_path):
    net, pid = _overlay_project(tmp_path)
    slug = "game"
    saves.save(net, slug)
    folder = saves.default_folder(net, slug)
    manifest = json.loads((folder / saves.MANIFEST).read_text())
    assert len(manifest["layout"]) == 2 and {entry["vram"] for entry in manifest["layout"]} == {4096}
    snapshot = [dict(row) for row in net.store.all(
        "SELECT name,vram,unit,status,matched_source FROM functions WHERE project_id=? ORDER BY name", pid)]
    with net.store.tx() as db:  # an existing project from main, whose progress folder has no baseline yet
        db.execute("DELETE FROM progress_state WHERE project_id=?", (pid,))
    net.progress = Progress(net)
    net.progress.sync(slug, force=True)
    assert [dict(row) for row in net.store.all(
        "SELECT name,vram,unit,status,matched_source FROM functions WHERE project_id=? ORDER BY name", pid)] == snapshot


def test_a_layout_that_cannot_be_applied_changes_neither_database_nor_folder(tmp_path):
    net, pid = _overlay_project(tmp_path)
    with net.store.tx() as db:
        db.execute("DELETE FROM functions WHERE project_id=?", (pid,))
        for name, address, size in (("f", 0x1000, 4), ("g", 0x1004, 4), ("h", 0x2000, 4), ("i", 0x2008, 4)):
            function = split.RomFunction(name, address, address - 0x1000 if address < 0x2000 else address - 0x2000,
                                         "", [split.AsmLine(address, address, 0x24020001, "addiu", "$v0, $zero, 1")],
                                         Path("unused.s"))
            db.execute("INSERT INTO functions(project_id,name,vram,size,n_insns,status,unit,asm) "
                       "VALUES(?,?,?,4,1,'open','',?)", (pid, name, address, net._asm_source(function)))
    net.reader = lambda proj: lambda address, n: b"\0\0\0\1"  # the gap is not padding
    saves.save(net, "game")
    folder = saves.default_folder(net, "game")
    path = folder / saves.MANIFEST
    manifest = json.loads(path.read_text())
    manifest["layout"] = [{"name": "f", "vram": 0x1000, "size": 8, "status": "open"},
                          {"name": "h", "vram": 0x2000, "size": 12, "status": "open"}]
    path.write_text(json.dumps(manifest), encoding="utf-8")
    db_before = "\n".join(net.store.conn.iterdump())
    folder_before = {p.relative_to(folder).as_posix(): p.read_bytes()
                     for p in folder.rglob("*") if p.is_file()}
    with pytest.raises(NetworkError, match="crosses a gap"):
        net.progress.sync("game", force=True)
    assert "\n".join(net.store.conn.iterdump()) == db_before
    assert {p.relative_to(folder).as_posix(): p.read_bytes()
            for p in folder.rglob("*") if p.is_file()} == folder_before


def test_a_layout_join_that_would_remove_a_match_is_refused(project):
    net, _, _ = project
    with net.store.tx() as db:
        for name, address in (("f", 4096), ("g", 4100)):
            function = split.RomFunction(name, address, address - 4096, "", [
                split.AsmLine(address - 4096, address, 0x24020001, "addiu", "$v0, $zero, 1")], Path("unused.s"))
            db.execute("UPDATE functions SET asm=? WHERE name=?", (net._asm_source(function), name))
        db.execute("UPDATE functions SET status='matched',matched_source='known match' WHERE name='g'")
    before = [dict(row) for row in net.store.all("SELECT * FROM functions ORDER BY name")]
    with pytest.raises(NetworkError, match="already matches"):
        saves._join_saved_layout(net, net._project("game"),
                                 [{"name": "f", "vram": 4096, "size": 8, "status": "open"}])
    assert [dict(row) for row in net.store.all("SELECT * FROM functions ORDER BY name")] == before


def test_joining_a_saved_layout_keeps_the_tails_attempts_and_says_what_joined(project):
    net, folder, _ = project
    agent, _ = net.local_agent("helper")
    with net.store.tx() as db:
        for name, address in (("f", 4096), ("g", 4100)):
            function = split.RomFunction(name, address, address - 4096, "", [
                split.AsmLine(address - 4096, address, 0x24020001, "addiu", "$v0, $zero, 1")], Path("unused.s"))
            db.execute("UPDATE functions SET asm=? WHERE name=?", (net._asm_source(function), name))
        head = db.execute("SELECT id,attempts FROM functions WHERE name='f'").fetchone()
        tail = db.execute("SELECT id FROM functions WHERE name='g'").fetchone()
        db.execute("UPDATE functions SET attempts=5 WHERE id=?", (tail["id"],))
        db.execute("INSERT INTO attempts(function_id,agent_id,score,compiled,context_version,source,created_at) "
                   "VALUES(?,?,0,1,1,'tail attempt',1)", (tail["id"], agent.id))
    report = []
    saves._join_saved_layout(net, net._project("game"), [{"name": "f", "vram": 4096, "size": 8}], report.append)
    joined = net.store.one("SELECT id,attempts FROM functions WHERE name='f'")
    assert joined["id"] == head["id"] and joined["attempts"] == head["attempts"] + 5
    assert net.store.one("SELECT function_id FROM attempts WHERE source='tail attempt'")["function_id"] == head["id"]
    assert not net.store.one("SELECT 1 FROM functions WHERE name='g'")
    assert any("joined g into f" in line and "1 attempt(s)" in line for line in report)


def _two_pieces(net, decided_at=None):
    with net.store.tx() as db:
        for name, address in (("f", 4096), ("g", 4100)):
            function = split.RomFunction(name, address, address - 4096, "", [
                split.AsmLine(address - 4096, address, 0x24020001, "addiu", "$v0, $zero, 1")], Path("unused.s"))
            db.execute("UPDATE functions SET asm=? WHERE name=?", (net._asm_source(function), name))
        if decided_at is not None:
            meta = json.dumps({"boundary_decision": {"action": "trim_start", "time": decided_at},
                               "gone": True, "boundary_classification": "padding"})
            db.execute("UPDATE functions SET meta=?,gone_mark=1 WHERE name='f'", (meta,))


def test_a_boundary_decision_made_after_the_save_is_not_joined_back(project):
    """A sync of a folder saved before a trim joined the pieces again and deleted the new function, leaving the body in
    no function."""
    net, _, _ = project
    _two_pieces(net, decided_at=2000.0)
    report = []
    saves._join_saved_layout(net, net._project("game"), [{"name": "f", "vram": 4096, "size": 8}], report.append,
                             saved_at=1000.0)
    assert net.store.one("SELECT 1 FROM functions WHERE name='g'")
    assert net.store.one("SELECT size FROM functions WHERE name='f'")["size"] == 4
    assert any("boundary decision" in line for line in report)


def test_a_join_of_an_older_decision_leaves_no_padding_mark_on_the_head(project):
    net, _, _ = project
    _two_pieces(net, decided_at=500.0)
    saves._join_saved_layout(net, net._project("game"), [{"name": "f", "vram": 4096, "size": 8}], saved_at=1000.0)
    head = net.store.one("SELECT size,meta,gone_mark FROM functions WHERE name='f'")
    assert head["size"] == 8 and head["gone_mark"] is None
    assert "gone" not in json.loads(head["meta"] or "{}")
    assert not net.store.one("SELECT 1 FROM functions WHERE name='g'")


def test_a_saved_layout_that_still_lists_a_joined_tail_keeps_the_join(project):
    """A save that kept the piece a join took in (it starts inside the joined function and ends where it ends) used
    to split the function again at that piece, leaving its first instruction as a function of its own."""
    from decompnet.app.engine.rooms import absorbed_entries

    net, _, _ = project
    with net.store.tx() as db:
        for name, address in (("f", 4096), ("g", 4100)):
            function = split.RomFunction(name, address, address - 4096, "", [
                split.AsmLine(address - 4096, address, 0x24020001, "addiu", "$v0, $zero, 1")], Path("unused.s"))
            db.execute("UPDATE functions SET asm=? WHERE name=?", (net._asm_source(function), name))
    layout = [{"name": "f", "vram": 4096, "size": 8, "status": "open"},
              {"name": "g", "vram": 4100, "size": 4, "status": "open"}]
    assert absorbed_entries(layout) == {"g"}
    assert absorbed_entries([*layout[:1], {**layout[1], "gone": True}]) == set()
    saves._join_saved_layout(net, net._project("game"), layout)
    net.apply_remote_layout("game", layout, [])
    rows = [(r["name"], r["vram"], r["size"]) for r in net.store.all(
        "SELECT name,vram,size FROM functions WHERE gone_mark IS NULL AND vram IN (4096,4100) ORDER BY vram")]
    assert rows == [("f", 4096, 8)]


def test_an_edit_arriving_during_a_save_is_read_on_the_next_pass(project, monkeypatch):
    net, folder, _ = project
    original = saves._publish
    done = False

    def publish(*args, **kwargs):
        nonlocal done
        result = original(*args, **kwargs)
        if not done:
            done = True
            (folder / "src").mkdir(exist_ok=True)
            (folder / "src/f.c").write_text("good concurrent PR", encoding="utf-8")
        return result

    monkeypatch.setattr(saves, "_publish", publish)
    net.set_instructions("game", "local setting")
    net.progress.sync("game", force=True)
    net.progress.sync("game", force=True)
    assert net._function("f", "game")["matched_source"] == "good concurrent PR"


def test_a_file_edit_between_acknowledgment_and_signature_is_read_next_time(project, monkeypatch):
    net, folder, _ = project
    with net.store.tx() as db:
        db.execute("UPDATE projects SET config=json_set(config,'$.instructions','local setting') WHERE slug='game'")
    progress = net.progress
    original = progress._signature
    calls = 0

    def signature(path):
        nonlocal calls
        calls += 1
        if calls == 2:  # after _read acknowledged the files, before the cache signature is stored
            (path / "src").mkdir(exist_ok=True)
            (path / "src/f.c").write_text("good late contributor edit", encoding="utf-8")
        return original(path)

    monkeypatch.setattr(progress, "_signature", signature)
    assert progress.sync("game", force=True)
    assert progress.sync("game", force=True)
    assert net._function("f", "game")["matched_source"] == "good late contributor edit"


def test_polishing_started_before_a_pull_cannot_replace_the_contribution(project):
    net, folder, _ = project
    (folder / "src").mkdir()
    path = folder / "src/f.c"
    path.write_text("good original", encoding="utf-8")
    net.progress.sync("game", force=True)
    agent, _ = net.local_agent("helper")
    with pytest.raises(NetworkError, match="changed while this attempt compiled"):
        with net.progress.judging("game"):
            path.write_text("good PR", encoding="utf-8")
            worker = threading.Thread(target=lambda: net.progress.sync("game", force=True))
            worker.start()
            worker.join(timeout=5)
            assert not worker.is_alive()
            net.readability._readable(net._project("game"), net._function("f", "game"), agent, "stale polish")
    assert net._function("f", "game")["matched_source"] == "good PR"


def test_read_only_view_does_not_bypass_judging_synchronization(project, monkeypatch):
    net, _, _ = project
    calls = []
    monkeypatch.setattr(net.progress, 'sync', lambda slug, **kwargs: calls.append((slug, kwargs.get('force'))))
    with net.progress.view():
        net.project_row('game')
        assert calls == []
        with net.progress.judging('game'):
            pass
    # (the last full check is on record and nothing a judge reads changed: Progress.check_for_judging; nor did the
    # judge change anything saved: Progress.unchanged)
    assert calls == []
    assert not net.progress.viewing


def test_sync_activity_is_project_scoped_and_cleared_on_failure(project, monkeypatch):
    net, folder, _ = project
    slug = "game"
    entered, release = threading.Event(), threading.Event()
    errors = []
    def blocked_sync(*args, **kwargs):
        net.progress._activity(slug, phase='Verifying saved functions', done=3, total=8,
                               function='func_80001000', matched=2, lost=1)
        entered.set()
        assert release.wait(3)
        raise RuntimeError('verification failed')
    monkeypatch.setattr(net.progress, '_sync', blocked_sync)
    net.progress.signatures.clear()
    manifest(folder,instructions="external edit requires synchronization")
    def run():
        try:
            net.progress.sync(slug, force=True)
        except RuntimeError as exc:
            errors.append(str(exc))
    worker = threading.Thread(target=run)
    worker.start()
    try:
        assert entered.wait(3)
        status = net.progress.status(slug)
        assert status['done'] == 3 and status['total'] == 8
        assert status['function'] == 'func_80001000'
        assert status['elapsed_seconds'] >= 0
        assert net.progress.status('another-project') is None
    finally:
        release.set()
        worker.join(4)
    assert errors == ['verification failed']
    assert net.progress.status(slug) is None


def test_judging_lock_does_not_claim_saved_progress_is_running(project):
    net, _, _ = project
    slug = "game"
    with net.progress._project_lock(slug):
        assert not net.progress.syncing(slug)


def test_saved_judge_reports_counts_including_missing_sources(project):
    net, folder, _ = project
    updates = []
    def report(line):
        pass
    report.progress = lambda **fields: updates.append(fields)
    rows = net.store.all("SELECT * FROM functions WHERE project_id=(SELECT id FROM projects WHERE slug='game')")
    result = saves._judge_saved(net, 'game', folder, {}, {row['name']: row for row in rows},
                               {'f': {'vram': 4096, 'matched_by': 'autopilot'},
                                'g': {'vram': 4100, 'matched_by': 'autopilot'}}, report,
                               files={'src/f.c': 'good source'})
    assert result['matched'] == 1 and result['lost'] == ['g']
    assert updates[0]['phase']=='Preparing saved verification'
    assert [(item['done'], item['total'], item['function']) for item in updates
            if item.get('phase') in (None,'Verifying saved functions')] == [
        (0, 2, 'f'), (1, 2, 'g'), (2, 2, None)]


def test_pause_keeps_ui_snapshot_readable_and_gates_mutations(project):
    net, _, _ = project
    net.progress.pause('game')
    assert net.progress.status('game')['paused']
    with net.progress.view():
        assert net._project('game')['slug'] == 'game'
    with pytest.raises(NetworkError, match='verification is paused'):
        net.progress.sync('game', force=True)
    net.progress.resume('game')
    assert not net.progress.status('game')
    net.progress.sync('game', force=True)


def test_imported_best_promotes_source_and_manifest_together(project):
    net, folder, judged = project
    (folder/'best').mkdir()
    (folder/'best/f.c').write_text('good new draft')
    assert net.progress.sync('game',force=True)
    assert net._function('f','game')['status']=='matched'
    assert (folder/'src/f.c').read_text()=='good new draft\n'
    assert not (folder/'best/f.c').exists()
    data=json.loads((folder/saves.MANIFEST).read_text())
    assert 'matched_by' in data['functions']['f']
    assert net.progress.results['game']['matched']==1
    assert net.progress.results['game']['best']==0
    # A no-op save and a fresh Progress instance must not reopen or lose the match.
    net.progress.sync('game',force=True)
    net.progress=Progress(net)
    net.progress.sync('game',force=True)
    assert net._function('f','game')['matched_source']=='good new draft'
    assert (folder/'src/f.c').read_text()=='good new draft\n'


def test_post_judge_promotion_does_not_overwrite_concurrent_editor(project,monkeypatch):
    net,folder,_=project
    (folder/'best').mkdir()
    best=folder/'best/f.c'
    best.write_text('good new draft')
    publish=saves._publish
    def racing(folder,files,*args,**kwargs):
        if 'src/f.c' in files and kwargs.get('expected',{}).get('best/f.c')=='good new draft':
            best.write_text('new editor contribution')
        return publish(folder,files,*args,**kwargs)
    monkeypatch.setattr(saves,'_publish',racing)
    net.progress.sync('game',force=True)
    assert best.read_text()=='new editor contribution'
    assert not (folder/'src/f.c').exists()
    monkeypatch.setattr(saves,'_publish',publish)
    net.progress.sync('game',force=True)
    assert net._function('f','game')['best_source']=='new editor contribution'


@pytest.mark.parametrize('platform',['n64','ps2'])
def test_exported_assembly_local_symbols_can_be_verified_again(project,platform):
    net,folder,_=project
    pid=net._project('game')['id']
    names=['.L00100380','.Ltmp0','.Lfunction_end']
    cfg=json.loads(net._project('game')['config']);cfg['platform']=platform
    with net.store.tx() as db:
        db.execute('UPDATE projects SET config=? WHERE id=?',(json.dumps(cfg),pid))
        for i,name in enumerate(names):
            db.execute('INSERT INTO symbols(project_id,name,address,size,kind) VALUES(?,?,?,?,?)',
                       (pid,name,0x100380+i*4,0,'data'))
    net.progress.sync('game',force=True)
    saved=(folder/saves.MANIFEST).read_bytes()
    data=json.loads(saved)
    assert set(names)<={s['name'] for s in data['symbols']}
    net.progress.sync('game',force=True)
    assert (folder/saves.MANIFEST).read_bytes()==saved


def test_a_name_whose_kind_recovery_left_unknown_saves(project):
    """Reviewed-tail recovery names an address it can't classify with kind 'unknown' (reviewed_code.py); an N64
    game's save then stopped at its own check ("symbol 'AW' has an invalid name, address, size or kind")."""
    net,folder,_=project
    pid=net._project('game')['id']
    with net.store.tx() as db:
        db.execute('INSERT INTO symbols(project_id,name,address,size,kind) VALUES(?,?,?,?,?)',(pid,'AW',0x100390,0,'unknown'))
    net.progress.sync('game',force=True)
    assert {'name':'AW','address':0x100390,'size':0,'kind':'unknown'} in json.loads((folder/saves.MANIFEST).read_bytes())['symbols']


@pytest.mark.parametrize('name',['../bad','.L../bad','.Lbad/name','bad-name','label:','a;evil',''])
def test_assembly_label_support_does_not_allow_paths_or_invalid_symbols(project,name):
    net,folder,_=project
    manifest(folder,symbols=[{'name':name,'address':4,'size':0,'kind':'data'}])
    before=(folder/saves.MANIFEST).read_bytes()
    with pytest.raises(NetworkError,match='invalid name'):
        net.progress.sync('game',force=True)
    assert (folder/saves.MANIFEST).read_bytes()==before


def test_non_numeric_assembly_labels_are_not_allowed_as_c_layout_names(project):
    net,folder,_=project
    manifest(folder,layout=[{'name':'.Ltmp0','vram':0x100380,'size':4,'status':'open'}])
    with pytest.raises(NetworkError,match='layout entry'):
        net.progress.sync('game',force=True)


@pytest.mark.parametrize('name', ['.L00001004', '.L00001004_code_80001000'])
def test_numeric_assembly_label_piece_saves_and_opens_again(project, name):
    net, folder, _ = project
    with net.store.tx() as db:
        db.execute("UPDATE functions SET name=? WHERE name='g'", (name,))
    net.progress.sync('game', force=True)
    manifest(folder, instructions='edited in the folder')
    net.progress.sync('game', force=True)
    names = [row['name'] for row in json.loads((folder / saves.MANIFEST).read_text())['layout']]
    assert name in names


def test_verification_counters_reach_import_job_logger(project):
    net, folder, _ = project
    (folder / 'src').mkdir()
    (folder / 'src/f.c').write_text('good', encoding='utf-8')
    snapshots = []
    def report(line):
        pass
    report.progress = lambda value: snapshots.append(dict(value))
    net.progress.sync('game', force=True, logger=report)
    measured = [p for p in snapshots if p.get('total')]
    assert measured
    assert measured[0]['done'] == 0
    assert measured[-1]['done'] == measured[-1]['total'] == 1


def test_periodic_autosave_keeps_dirty_saves_prompt_and_finds_in_place_edits(project,monkeypatch):
    net,folder,judged=project
    clock=[100.0]
    monkeypatch.setattr(saves.time,'monotonic',lambda:clock[0])
    auto=saves.Autosave(net)
    auto.run_once(force=False)
    with net.store.tx() as db:
        db.execute("UPDATE functions SET best_source='draft',best_score=10 WHERE name='f'")
    clock[0]+=1
    assert auto.run_once(force=False)==['game']
    path=folder/'best/f.c'
    assert path.read_text()=='draft\n'
    # An editor can change a file without updating the containing folder's stat.
    directory_stamp=path.parent.stat()
    path.write_text('changed draft\n')
    import os
    os.utime(path.parent,ns=(directory_stamp.st_atime_ns,directory_stamp.st_mtime_ns))
    clock[0]+=15
    auto.run_once(force=False)
    assert net._function('f','game')['best_source']=='changed draft\n'


def test_source_edit_preserves_unchanged_note_history_and_ids(project, monkeypatch):
    net, folder, judged = project
    (folder / 'src').mkdir(exist_ok=True)
    path = folder / 'src/f.c'
    path.write_text('good original')
    net.progress.sync('game', force=True)
    agent, _ = net.local_agent('reviewer')
    net.add_note(agent, 'game', 'temporary history', 'g')
    temporary = net.store.one("SELECT id FROM notes WHERE text='temporary history'")['id']
    net.add_note(agent, 'game', 'existing history', 'f')
    with net.store.tx() as db:
        db.execute('DELETE FROM notes WHERE id=?',(temporary,))
    net.progress.sync('game', force=True)
    before = [dict(r) for r in net.store.all('SELECT id,text,created_at FROM notes WHERE project_id=1 ORDER BY id')]
    assert before
    original = net.add_note
    def no_replay(agent, slug, text, function=None, **kwargs):
        assert text != 'existing history', 'An unchanged history must not be replayed'
        return original(agent, slug, text, function, **kwargs)
    monkeypatch.setattr(net, 'add_note', no_replay)
    path.write_text('good edited')
    net.progress.sync('game', force=True)
    assert [dict(r) for r in net.store.all('SELECT id,text,created_at FROM notes WHERE project_id=1 ORDER BY id')] == before
    assert judged[-1] == ('f', 'good edited')


def test_manifest_note_changes_still_replace_history(project):
    net, folder, _ = project
    agent, _ = net.local_agent('reviewer')
    net.add_note(agent, 'game', 'remove this history', 'f')
    net.progress.sync('game', force=True)
    manifest(folder, notes=[{'function': 'f', 'text': 'imported history', 'by': 'contributor'}])
    net.progress.sync('game', force=True)
    texts = [r['text'] for r in net.store.all('SELECT text FROM notes WHERE project_id=1')]
    assert 'remove this history' not in texts
    assert any('imported history' in text for text in texts)


def test_source_edit_keeps_note_added_after_database_render(project, monkeypatch):
    net, folder, _ = project
    (folder / 'src').mkdir(exist_ok=True)
    path = folder / 'src/f.c'
    path.write_text('good original')
    net.progress.sync('game', force=True)
    agent, _ = net.local_agent('reviewer')
    net.add_note(agent, 'game', 'original history', 'f')
    net.progress.sync('game', force=True)
    render = saves._render
    inserted = []
    def render_with_note(*args, **kwargs):
        result = render(*args, **kwargs)
        if not inserted:
            inserted.append(True)
            net.add_note(agent, 'game', 'concurrent history', 'f')
        return result
    monkeypatch.setattr(saves, '_render', render_with_note)
    path.write_text('good edited')
    net.progress.sync('game', force=True)
    texts = [r['text'] for r in net.store.all('SELECT text FROM notes WHERE project_id=1')]
    assert inserted and 'original history' in texts and 'concurrent history' in texts


def test_background_autosave_cancellation_rolls_back_restore_and_explicit_save_still_works(project, monkeypatch):
    net, folder, judged = project
    manifest(folder, notes=[{'by':'worker','text':'contribution','function':'f'}])
    changed = (folder / saves.MANIFEST).read_text()
    cancelled = threading.Event()
    original = saves._apply_context
    def apply(*args, **kwargs):
        result = original(*args, **kwargs)
        cancelled.set()
        return result
    def report(message):pass
    def check():
        if cancelled.is_set():raise saves._AutosavePaused('Paused')
    report.check_cancel = check
    with monkeypatch.context() as patch:
        patch.setattr(saves, '_apply_context', apply)
        with pytest.raises(saves._AutosavePaused):
            net.progress.sync('game', force=True, logger=report)
    assert not net.store.all('SELECT * FROM notes')
    assert (folder / saves.MANIFEST).read_text() == changed
    assert 'game' not in net.progress.errors
    assert not net.progress.syncing('game')
    assert net.progress.sync('game', force=True)
    assert net.store.one('SELECT text FROM notes')['text']=='contribution'


@pytest.mark.parametrize('metadata',[
    {'instructions':'Documented workflow guidance'},
    {'notes':[{'function':'g','text':'A contributor note','by':'contributor'}]},
])
def test_metadata_pull_during_compile_does_not_discard_result(project,metadata):
    net,folder,judged=project
    agent,_=net.local_agent('helper')
    errors=[]
    def pull():
        try:net.progress.sync('game',force=True)
        except BaseException as error:errors.append(error)
    with net.progress.judging('game'):
        manifest(folder,**metadata)
        worker=threading.Thread(target=pull);worker.start();worker.join(timeout=5)
        assert not worker.is_alive() and not errors
        net._record(net._function('f','game'),agent,10,'candidate C',1,matched=False)
    assert net._function('f','game')['best_source']=='candidate C'
    assert judged==[]
    if 'instructions' in metadata:
        assert net.instructions('game')==metadata['instructions']
    else:
        assert net.store.one("SELECT text FROM notes WHERE text='A contributor note'") is not None


def test_verification_estimate_uses_completed_functions_and_hides_when_paused(monkeypatch):
    from decompnet.app import progress
    worker=Progress.__new__(Progress)
    worker.local=threading.local()
    worker.activity={}
    worker.activity_lock=threading.Lock()
    now=[100.0]
    monkeypatch.setattr(progress.time,'monotonic',lambda:now[0])
    worker._activity('game',phase='Verifying saved functions',done=0,total=10)
    assert worker.status('game')['remaining_seconds'] is None
    now[0]=112.0
    worker._activity('game',done=3)
    assert worker.status('game')['remaining_seconds']==28
    assert worker.status('other') is None
    worker._activity('game',paused=True)
    assert worker.status('game')['remaining_seconds'] is None
    worker._activity('game',phase='Saving verified progress',paused=False,done=10,total=10)
    assert worker.status('game')['remaining_seconds'] is None


def test_verification_banner_exposes_reason_counters_and_progress():
    root=Path(__file__).parents[1]/'src/decompnet/app/static'
    html=(root/'index.html').read_text()
    js=(root/'js/project.js').read_text()
    assert '<section class="notice verification-banner" id="progressSyncNotice"' in html
    assert 'id="progressSyncReason"' in html
    assert 'id="progressSyncBar" role="progressbar"' in html
    assert 'remaining_seconds' in js and 'Estimating time remaining' in js
    assert 'sync.done / sync.total' in js


@pytest.mark.parametrize('fail',[False,True])
def test_progress_batch_defers_sync_across_threads_and_flushes_once(monkeypatch,fail):
    worker=Progress(SimpleNamespace(store=SimpleNamespace(_local=threading.local())))
    original=worker.sync
    flushes=[]
    def sync(slug,**kwargs):
        if worker._batching(slug):
            return original(slug,**kwargs)
        flushes.append(slug)
        return False
    monkeypatch.setattr(worker,'sync',sync)
    def run():
        with worker.batch('game'):
            for _ in range(5):assert worker.sync('game',force=True) is False
            worker_thread=threading.Thread(target=lambda:worker.sync('game',force=True))
            worker_thread.start();worker_thread.join(2)
            assert not worker_thread.is_alive()
            with worker.batch('game'):
                assert worker.sync('game') is False
            assert flushes==['game']
            assert not worker._batching('other')
            if fail:raise NetworkError('candidate failed')
    if fail:
        with pytest.raises(NetworkError,match='candidate failed'):run()
    else:run()
    assert flushes==['game','game']
    assert not worker._batching('game')


def test_affected_progress_checks_follow_effective_profiles_and_private_headers():
    from decompnet.app.progress import affected_functions
    old={'compiler':{'toolchain':'gcc','flags':['-O2']},
         'headers':{'':'common.h','private':'private.h'}}
    rows=[{'name':'a','unit':'','vram':4,'rom_offset':4},
          {'name':'b','unit':'private','vram':4,'rom_offset':16}]
    new=json.loads(json.dumps(old))
    new['function_compilers']={'16:4':{'vram':4,'toolchain':'gcc','flags':['-O0']}}
    assert affected_functions(old,new,set(),rows)=={'b'}
    assert affected_functions(old,old,{'include/private.h'},rows)=={'b'}
    assert affected_functions(old,old,{'include/common.h'},rows)=={'a'}
    assert affected_functions(old,old,{'src/a.c'},rows)=={'a'}
    assert affected_functions(old,old,{'README.md'},rows)==set()
    assert affected_functions(old,old,{'include/unknown.h'},rows) is None
    new['symbols']=[{'name':'data','address':16}]
    assert affected_functions(old,new,set(),rows) is None


def test_a_rename_is_not_a_shared_change_that_rechecks_every_match():
    """A rename (polishing's rename_symbol) only changes names: one reopened all of a game's ~1,000 matches at once
    (each judged again one compile at a time), and the project showed 38 of 300 matched for half an hour."""
    from decompnet.app.progress import affected_functions
    old={'compiler':{'toolchain':'gcc','flags':['-O2']},'headers':{'':'common.h'},
         'symbols':[{'name':'func_80000010','address':16,'kind':'func','size':8},
                    {'name':'D_80000100','address':256,'kind':'data','size':4}],
         'layout':[{'name':'func_80000004','vram':4,'size':12},{'name':'func_80000010','vram':16,'size':8}]}
    rows=[{'name':'func_80000004','unit':'','vram':4,'rom_offset':4},
          {'name':'readStatus','unit':'','vram':16,'rom_offset':16}]
    new=json.loads(json.dumps(old))
    new['symbols'][0]['name']='readStatus'
    new['layout'][1]['name']='readStatus'
    assert affected_functions(old,new,set(),rows)=={'readStatus'}
    # (its callers' C and the header it rewrote are changed files, judged as usual)
    assert affected_functions(old,new,{'src/func_80000004.c'},rows)=={'readStatus','func_80000004'}
    moved=json.loads(json.dumps(new));moved['symbols'][0]['address']=20
    assert affected_functions(old,moved,set(),rows) is None
    resized=json.loads(json.dumps(new));resized['layout'][1]['size']=12
    assert affected_functions(old,resized,set(),rows) is None
    # (the first rename of a func_<address> function adds its symbol: still only a name)
    first=json.loads(json.dumps(new));first['layout'][0]['name']='initAudio'
    first['symbols'].append({'name':'initAudio','address':4,'kind':'func','size':12})
    rows2=[dict(rows[0],name='initAudio'),rows[1]]
    assert affected_functions(new,first,set(),rows2)=={'initAudio'}
    data=json.loads(json.dumps(new));data['symbols'].append({'name':'D_new','address':512,'kind':'data','size':4})
    assert affected_functions(new,data,set(),rows) is None


def test_default_compiler_change_does_not_recheck_overridden_functions():
    from decompnet.app.progress import affected_functions
    old={'compiler':{'toolchain':'gcc','flags':['-O2']},
         'compiler_ranges':[{'start':16,'end':32,'toolchain':'gcc','flags':['-O1']}]}
    new=json.loads(json.dumps(old));new['compiler']['flags']=['-O0']
    rows=[{'name':'a','unit':'','vram':4,'rom_offset':4},
          {'name':'b','unit':'','vram':16,'rom_offset':16}]
    assert affected_functions(old,new,set(),rows)=={'a'}


def test_private_header_pull_rechecks_only_its_function_and_keeps_other_match(project):
    net,folder,judged=project
    pid=net.project_row('game')['id']
    with net.store.tx() as db:
        db.execute("UPDATE functions SET unit='private' WHERE name='g'")
        db.execute("INSERT INTO context_versions(project_id,version,header,created_at,unit) VALUES(?,2,'private header',0,'private')",(pid,))
    net.progress.sync('game',force=True)
    (folder/'src').mkdir(exist_ok=True)
    for name in ('f','g'):(folder/f'src/{name}.c').write_text('good C')
    net.progress.sync('game',force=True)
    before=net._function('f','game')['matched_source']
    judged.clear()
    data=json.loads((folder/saves.MANIFEST).read_text())
    (folder/'include'/data['headers']['private']).write_text('changed private header')
    net.progress.sync('game',force=True)
    assert [name for name,_ in judged]==['g']
    assert net._function('f','game')['matched_source']==before
    assert net._function('f','game')['status']=='matched'


@pytest.mark.parametrize('code,expected',[(errno.ENOSPC,'disk space'),(errno.EMFILE,'open-file limit')])
def test_progress_resource_failure_reports_the_actual_host_problem(project,monkeypatch,code,expected):
    net,folder,_=project
    def unavailable(*args,**kwargs):raise OSError(code,'synthetic host resource failure','/volume/tmp/compiler-child')
    monkeypatch.setattr(net,'attempt',unavailable)
    (folder/'src').mkdir(exist_ok=True)
    (folder/'src'/'f.c').write_text('good C',encoding='utf-8')
    with pytest.raises(NetworkError,match=expected):net.progress.sync('game',force=True)
    error=net.progress.errors['game']
    assert expected in error
    assert 'git operation' not in error and 'permissions' not in error


def test_background_checks_are_quiet_until_a_full_recheck_is_known(project, monkeypatch):
    net, folder, _ = project
    observed = []
    recheck = net._saved_match_verdict
    def observe_recheck(*args, **kwargs):
        observed.append(net.progress.status('game'))
        return recheck(*args, **kwargs)
    monkeypatch.setattr(net, '_saved_match_verdict', observe_recheck)
    (folder/'src').mkdir(exist_ok=True)
    for name in ('f', 'g'):
        (folder/f'src/{name}.c').write_text('good original')
    net.progress.sync('game', force=True)
    observed.clear()
    (folder/'src/f.c').write_text('good changed')
    net.progress.sync('game', force=True)
    assert observed and all(s['full_recheck'] is False for s in observed)
    observed.clear()
    data = json.loads((folder/saves.MANIFEST).read_text())
    (folder/'include'/data['headers']['']).write_text('changed shared header')
    net.progress.sync('game', force=True)
    assert observed and all(s['full_recheck'] is True for s in observed)
    assert net.progress.status('game') is None
    initial = []
    original_sync = net.progress._sync
    def sync(*args, **kwargs):
        initial.append(net.progress.status('game'))
        return original_sync(*args, **kwargs)
    monkeypatch.setattr(net.progress, '_sync', sync)
    net.progress.signatures.clear()
    manifest(folder,instructions="external edit requires synchronization")
    net.progress.sync('game', force=True)
    assert initial and initial[0]['phase'] == 'Comparing saved files'
    assert initial[0]['full_recheck'] is False


@pytest.mark.parametrize('fails', [False, True])
def test_sync_reports_project_and_verification_waits_without_changing_lock_behavior(project, monkeypatch, fails):
    from decompnet import request_timing
    net, _, _ = project
    worker = net.progress
    clock = [0.]
    events = []
    class Lock:
        def __init__(self, name, wait):
            self.name, self.wait = name, wait
        def __enter__(self):
            events.append('enter '+self.name)
            clock[0] += self.wait
            if fails and self.name == 'verification':
                raise RuntimeError('synthetic lock failure')
        def __exit__(self, *args):
            events.append('exit '+self.name)
        def acquire(self, *, blocking):
            assert blocking is False
            self.__enter__()
            return True
        def release(self):self.__exit__()
    monkeypatch.setattr(worker, '_batching', lambda slug: False)
    monkeypatch.setattr(worker, '_state', lambda pid: None)
    def imported(*args, admit):
        admit(lambda: True)
        return False
    monkeypatch.setattr(worker, '_sync', imported)
    monkeypatch.setattr(worker, '_signature', lambda folder: ())
    monkeypatch.setattr(worker, '_stamp', lambda folder: ())
    monkeypatch.setattr(worker, '_check_paused', lambda slug: None)
    monkeypatch.setattr(worker, '_project_lock', lambda slug: Lock('project', 5.))
    monkeypatch.setattr(worker, 'verification_slot', Lock('verification', 7.))
    monkeypatch.setattr(request_timing, 'time', SimpleNamespace(monotonic=lambda: clock[0]))
    with request_timing.capture() as metrics:
        if fails:
            with pytest.raises(RuntimeError, match='synthetic lock failure'):
                worker.sync('game')
        else:
            assert worker.sync('game') is False
    assert metrics['progress_project_lock_wait'] == 5.
    assert metrics['progress_sync'] == 12.
    if not fails:
        assert metrics['progress_verification_wait'] == 7.
        assert events == ['enter project', 'enter verification', 'exit verification', 'exit project']
    else:
        assert events == ['enter project', 'enter verification', 'exit project']
    assert request_timing._current.get() is None


@pytest.mark.parametrize('force', [False, True])
def test_unchanged_project_check_does_not_wait_for_another_projects_verification(project, force):
    from concurrent.futures import ThreadPoolExecutor, TimeoutError
    net, _, _ = project
    worker = net.progress
    blocked = False
    # Another project's expensive verification owns the shared slot.
    worker.verification_slot.acquire()
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(worker.sync, 'game', force=force)
        try:
            try:
                result = future.result(timeout=2)
            except TimeoutError:
                blocked = True
        finally:
            worker.verification_slot.release()
        if blocked:
            future.result(timeout=5)
    assert not blocked, 'An unchanged-project read waited behind unrelated verification'
    assert result is False


def test_real_progress_edit_still_waits_for_shared_verification(project, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    net, folder, judged = project
    worker = net.progress
    (folder/'src').mkdir(exist_ok=True)
    (folder/'src/f.c').write_text('good changed')
    entered = threading.Event()
    slot = worker.verification_slot
    class Slot:
        def acquire(self, *, blocking):
            entered.set()
            return slot.acquire(blocking=blocking)
        def release(self):slot.release()
    monkeypatch.setattr(worker, 'verification_slot', Slot())
    slot.acquire()
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(worker.sync, 'game', force=True)
        try:
            assert entered.wait(2)
            assert not future.done() and not judged
        finally:
            slot.release()
        assert future.result(timeout=5)
    assert judged == [('f', 'good changed')]
    assert net._function('f', 'game')['status'] == 'matched'



@pytest.mark.parametrize('force', [False, True])
@pytest.mark.parametrize('change', ['best', 'match', 'metadata'])
def test_local_publication_does_not_wait_for_unrelated_verification(project, force, change):
    from concurrent.futures import ThreadPoolExecutor, TimeoutError
    net, folder, judged = project
    with net.store.tx() as db:
        if change == 'metadata':
            db.execute("INSERT INTO notes(project_id,function_id,text,created_at) SELECT project_id,id,'new note',1 "
                       "FROM functions WHERE name='f'")
        else:
            db.execute("UPDATE functions SET best_source='good new source',best_score=10 WHERE name='f'")
            if change == 'match':
                db.execute("UPDATE functions SET status='matched',matched_source='good new source' WHERE name='f'")
    worker = net.progress
    worker.blocked['game'] = (None, None, None)
    worker.errors['game'] = 'Previous compiler gate'
    worker.verification_slot.acquire()
    blocked = False
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(worker.sync, 'game', force=force)
        try:
            try:
                result = future.result(timeout=2)
            except TimeoutError:
                blocked = True
        finally:
            worker.verification_slot.release()
        if blocked:future.result(timeout=5)
    assert not blocked, 'Local publishing waited behind another project while owning its project lock'
    assert result is True and not judged
    assert 'game' not in worker.blocked and 'game' not in worker.errors
    if change == 'metadata':
        assert saves.read_manifest(folder)['notes'][0]['text'] == 'new note'
    else:
        assert (folder/('src' if change=='match' else 'best')/'f.c').read_text() == 'good new source\n'
    assert not worker.sync('game', force=True)  # publication acknowledged the actual files and dirty tokens


def test_racing_edit_during_local_publication_falls_back_to_verification(project, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    net, folder, judged = project
    with net.store.tx() as db:
        db.execute("UPDATE functions SET best_source='good local',best_score=10 WHERE name='f'")
    original = saves._render_partial
    edited = False
    def render(*args, **kwargs):
        nonlocal edited
        result = original(*args, **kwargs)
        if not edited:
            edited = True
            (folder/'best').mkdir(exist_ok=True)
            (folder/'best/f.c').write_text('good editor')
        return result
    monkeypatch.setattr(saves, '_render_partial', render)
    entered = threading.Event()
    slot = net.progress.verification_slot
    class Slot:
        def acquire(self, *, blocking):
            entered.set()
            return slot.acquire(blocking=blocking)
        def release(self):slot.release()
    monkeypatch.setattr(net.progress, 'verification_slot', Slot())
    slot.acquire()
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(net.progress.sync, 'game', force=True)
        try:
            assert entered.wait(2)
            assert not future.done() and not judged
            assert (folder/'best/f.c').read_text() == 'good editor'
        finally:
            slot.release()
        assert future.result(timeout=5)
    assert ('f', 'good editor') in judged
    assert net._function('f','game')['matched_source'] == 'good editor'


def test_progress_rejected_link_names_the_relative_path_without_following_it(tmp_path):
    from decompnet.app.progress import _read

    folder = tmp_path / 'progress'
    (folder / 'src').mkdir(parents=True)
    outside = tmp_path / 'outside.c'
    outside.write_text('private source must not be included')
    (folder / 'src' / 'bad.c').symlink_to(outside)
    with pytest.raises(NetworkError) as caught:
        _read(folder)
    assert 'src/bad.c' in str(caught.value)
    assert 'symbolic link' in str(caught.value)
    assert 'private source' not in str(caught.value)
    assert outside.read_text() == 'private source must not be included'


def test_progress_wrong_file_type_names_the_path(tmp_path):
    from decompnet.app.progress import _read

    folder = tmp_path / 'progress'
    (folder / 'best' / 'bad.c').mkdir(parents=True)
    with pytest.raises(NetworkError) as caught:
        _read(folder)
    assert 'best/bad.c' in str(caught.value)
    assert 'regular file' in str(caught.value)


@pytest.mark.parametrize('code', [2, 13, 5])
def test_sync_filesystem_failure_preserves_cause_and_names_path(project, monkeypatch, code):
    import errno

    net, folder, _ = project
    filename = str(folder / 'include' / 'context.h')
    original = OSError(code, 'synthetic host failure', filename)

    def fail(*args, **kwargs):
        raise original

    monkeypatch.setattr(net.progress, '_sync', fail)
    monkeypatch.setattr(net.progress, '_state', lambda pid: None)
    with pytest.raises(NetworkError) as caught:
        net.progress.sync('game', force=True)
    assert caught.value.__cause__ is original
    assert filename in str(caught.value)
    assert errno.errorcode[code] in str(caught.value)
    assert net.progress.errors['game'] == str(caught.value)


def test_filesystem_diagnostics_bound_and_escape_paths_without_exception_payload(project, monkeypatch):
    net, _, _ = project
    original = OSError(errno.EIO, 'private source must not be printed', 'bad\n' + 'x' * 800)

    def fail(*args, **kwargs):
        raise original

    monkeypatch.setattr(net.progress, '_state', lambda pid: None)
    monkeypatch.setattr(net.progress, '_sync', fail)
    with pytest.raises(NetworkError) as caught:
        net.progress.sync('game', force=True)
    message = str(caught.value)
    assert 'private source' not in message
    assert "'bad\\n" in message and 'bad\n' not in message
    assert len(message) < 600


@pytest.mark.parametrize('phase', ['stat', 'read'])
def test_progress_read_restarts_whole_snapshot_when_a_listed_file_disappears(tmp_path, monkeypatch, phase):
    folder = tmp_path / 'progress'
    (folder / 'best').mkdir(parents=True)
    metadata = folder / saves.MANIFEST
    metadata.write_text('old manifest')
    disappearing = folder / 'best' / 'gone.c'
    disappearing.write_text('old candidate')
    calls = []

    def remove():
        calls.append(1)
        disappearing.unlink()
        metadata.write_text('new manifest')

    if phase == 'stat':
        original_scan = os.scandir

        @contextlib.contextmanager
        def after_listing(scan):
            def entries():
                for entry in scan:
                    if Path(entry.path) == disappearing and not calls:
                        remove()
                    yield entry
            with scan:
                yield entries()

        monkeypatch.setattr(os, 'scandir', lambda parent: after_listing(original_scan(parent)))
    else:
        original_read = Path.read_text

        def interrupted_read(path, *args, **kwargs):
            if path == disappearing and not calls:
                remove()
            return original_read(path, *args, **kwargs)

        monkeypatch.setattr(Path, 'read_text', interrupted_read)
    assert _read(folder) == {saves.MANIFEST:'new manifest'}
    assert calls == [1]  # No partially read old manifest survives the retry.


def test_progress_read_limits_disappearance_retries_and_keeps_last_cause(tmp_path, monkeypatch):
    folder = tmp_path / 'progress'
    (folder / 'best').mkdir(parents=True)
    path = folder / 'best' / 'moving.c'
    path.write_text('candidate')
    original = Path.read_text
    calls = []

    def missing(current, *args, **kwargs):
        if current == path:
            error = FileNotFoundError(errno.ENOENT, 'changing', str(current))
            calls.append(error)
            raise error
        return original(current, *args, **kwargs)

    monkeypatch.setattr(Path, 'read_text', missing)
    with pytest.raises(FileNotFoundError) as caught:
        _read(folder)
    assert len(calls) == 3 and caught.value is calls[-1]


def test_progress_read_does_not_retry_permission_failures(tmp_path, monkeypatch):
    folder = tmp_path / 'progress'
    (folder / 'src').mkdir(parents=True)
    path = folder / 'src' / 'protected.c'
    path.write_text('candidate')
    calls = []
    original = Path.read_text

    def denied(current, *args, **kwargs):
        if current == path:
            calls.append(1)
            raise PermissionError(errno.EACCES, 'denied', str(current))
        return original(current, *args, **kwargs)

    monkeypatch.setattr(Path, 'read_text', denied)
    with pytest.raises(PermissionError):
        _read(folder)
    assert calls == [1]


def test_progress_retry_rechecks_links_instead_of_following_replacement(tmp_path, monkeypatch):
    folder = tmp_path / 'progress'
    (folder / 'best').mkdir(parents=True)
    path = folder / 'best' / 'moving.c'
    path.write_text('candidate')
    outside = tmp_path / 'outside.c'
    outside.write_text('private target')
    original = Path.read_text
    calls = []

    def replaced(current, *args, **kwargs):
        if current == path:
            calls.append(1)
            path.unlink()
            path.symlink_to(outside)
            raise FileNotFoundError(errno.ENOENT, 'replaced', str(current))
        return original(current, *args, **kwargs)

    monkeypatch.setattr(Path, 'read_text', replaced)
    with pytest.raises(NetworkError,match='symbolic link'):
        _read(folder)
    assert calls == [1] and outside.read_text() == 'private target'


def test_set_aside_verdict_updates_preserve_unrelated_matches(project):
    net,folder,judged=project
    with net.store.tx() as db:
        db.execute("UPDATE functions SET status='matched',matched_source='good f',best_source='good f',best_score=0 WHERE name='f'")
    net.progress.sync('game',force=True)
    judged.clear()
    data=json.loads((folder/saves.MANIFEST).read_text())
    data['set_aside']=[{'name':'g','vram':4100,'not_c':{'model':{'model':'model','why':'assembly','t':1}}}]
    for entry in data['layout']:
        if entry['name']=='g':entry['status']='asm'
    (folder/saves.MANIFEST).write_text(json.dumps(data))
    net.progress.sync('game',force=True)
    assert net._function('f','game')['status']=='matched'
    assert net._function('g','game')['status']=='asm'
    assert judged==[]
    data=json.loads((folder/saves.MANIFEST).read_text())
    data['set_aside'][0]['not_c']['model']['why']='more evidence for the same verdict'
    (folder/saves.MANIFEST).write_text(json.dumps(data))
    net.progress.sync('game',force=True)
    assert judged==[] and net._function('f','game')['status']=='matched'
    assert not net.progress.sync('game',force=True)
    net.progress=Progress(net)
    assert not net.progress.sync('game',force=True)
    assert judged==[]


def test_restore_batches_set_aside_rows_and_keeps_same_address_overlays_separate(project):
    net, _, _ = project
    store = net.project_store('game')
    pid = net.project_row('game', sync=False)['id']
    with store.tx() as db:
        db.execute("INSERT INTO functions(project_id,name,vram) VALUES(?,'overlay',4096)", (pid,))
        db.execute('CREATE TABLE restored_updates(name TEXT)')
        db.execute("CREATE TRIGGER record_restore AFTER UPDATE OF status,meta ON functions "
                   "BEGIN INSERT INTO restored_updates VALUES(NEW.name); END")
    items = [
        {'name': 'f', 'vram': 4096, 'asm_code': 'first overlay'},
        {'name': 'unknown overlay', 'vram': 4096, 'asm_code': 'ambiguous'},
        {'name': 'former g', 'vram': 4100, 'asm_code': 'unique address'},
        {'name': 'g', 'vram': 4100, 'not_c': {'model': {'why': 'second record'}}},
    ]
    saves._restore_set_aside(store, pid, items)
    rows = {row['name']: row for row in store.all('SELECT name,status,meta FROM functions')}
    assert json.loads(rows['f']['meta'])['asm_code'] == 'first overlay'
    assert rows['overlay']['status'] == 'open'
    assert rows['g']['status'] == 'asm'
    assert json.loads(rows['g']['meta']) == {
        'asm_code': 'unique address', 'not_c': {'model': {'why': 'second record'}},
    }
    saves._restore_set_aside(store, pid, items)
    assert [row['name'] for row in store.all('SELECT name FROM restored_updates ORDER BY rowid')] == ['f', 'g']


def test_saved_verdict_preserves_current_local_sdk_evidence(project):
    import hashlib

    from decompnet.app.boundary_repairs import reason

    net, _, _ = project
    proj = net.project_row('game', sync=False)
    store = net.project_store(proj['id'])
    target = bytes.fromhex('000020210c00040000000000')
    proof = {'kind': 'sdk', 'verified': True, 'verification_method': 'builtin-sdk-digest',
             'bytes': len(target), 'target_sha256': hashlib.sha256(target).hexdigest()}
    with store.tx() as db:
        db.execute("UPDATE functions SET status='asm',target=?,meta=? WHERE name='f'",
                   (target, json.dumps({'verified_assembly': proof})))
        db.execute("UPDATE functions SET status='asm',target=?,meta=? WHERE name='g'",
                   (target[:-4], json.dumps({'verified_assembly': proof})))
    items = [{'name': name, 'vram': vram, 'verified_assembly': {**proof, 'verified': False},
              'asm_code': 'Saved assembly verdict'} for name, vram in [('f', 4096), ('g', 4100)]]
    for _ in range(2):
        saves._restore_set_aside(store, proj['id'], items)
    rows = {row['name']: row for row in store.all('SELECT name,status,target,meta FROM functions')}
    assert json.loads(rows['f']['meta']) == {
        'verified_assembly': proof, 'asm_code': 'Saved assembly verdict',
    }
    assert reason(net.console(proj), rows['f']) is None
    assert json.loads(rows['g']['meta'])['verified_assembly']['verified'] is False


def test_saved_verdict_notes_and_list_order_are_not_shared_linking_inputs():
    from copy import deepcopy

    from decompnet.app.progress import affected_functions
    old={'layout':[{'name':'a','vram':4,'size':4},{'name':'b','vram':4,'size':4}],
         'symbols':[{'name':'a','address':4},{'name':'b','address':4}],
         'set_aside':[{'name':'a','vram':4,'not_c':{'why':'old'}},{'name':'b','vram':4,'asm_code':'jr ra'}]}
    rows=[{'name':name,'vram':4,'unit':''} for name in ('a','b')]
    new=deepcopy(old);new['symbols'].reverse();new['set_aside'].reverse()
    new['set_aside'][1]['not_c']={'why':'updated','t':2}
    assert affected_functions(old,new,set(),rows)==set()
    new['set_aside'][0]['asm_code']='changed assembly'
    assert affected_functions(old,new,set(),rows)=={'b'}
    new['layout'][0]['size']=8
    assert affected_functions(old,new,set(),rows) is None


def test_merging_set_aside_records_keeps_same_address_overlays_separate():
    from copy import deepcopy

    from decompnet.app.progress import _merge_manifest
    old={'set_aside':[{'name':'a','vram':4,'asm_code':'first'}, {'name':'b','vram':4,'asm_code':'second'}]}
    new=deepcopy(old);new['set_aside'][0]['asm_code']='updated first'
    current=deepcopy(old);current['set_aside'][1]['asm_code']='updated second'
    merged=_merge_manifest(old,new,current)
    assert {entry['name']:entry['asm_code'] for entry in merged['set_aside']}=={'a':'updated first','b':'updated second'}

@pytest.mark.parametrize('platform', ['n64', 'ps1', 'ps2', 'psp'])
def test_foreground_judge_finishes_while_saved_compile_is_waiting(project, monkeypatch, platform):
    from concurrent.futures import Future, ThreadPoolExecutor
    from types import MethodType

    net, folder, judged = project
    with net.store.tx() as db:
        db.execute("UPDATE projects SET config=json_set(config,'$.platform',?)", (platform,))
    net.progress.sync('game', force=True)
    ordinary_attempt = net.attempt
    # Controlled compiler verdicts, through the real engine's foreground judging scope.
    monkeypatch.setattr(net, 'attempt', MethodType(RomNetwork.attempt, net))
    monkeypatch.setattr(net, '_attempt', ordinary_attempt)
    waiting, compilation = threading.Event(), Future()
    def checks(net, proj, folder, files, by_name, by_vram, saved, judge_code, check_cancel, verifying=(), rejudge_best=()):
        for name in saved:
            prepared = ('synthetic saved compile', compilation) if name == 'f' else None
            waiting.set()
            yield name, saved[name], 'src', files['src/'+name+'.c'], name, prepared
    monkeypatch.setattr(saves, '_saved_checks', checks)
    (folder/'src').mkdir(exist_ok=True)
    (folder/'src/f.c').write_text('good saved f')
    (folder/'src/g.c').write_text('good saved g')
    agent, _ = net.local_agent('you')
    with ThreadPoolExecutor(3) as pool:
        background = pool.submit(net.progress.sync, 'game', force=True)
        try:
            assert waiting.wait(5)
            foreground = pool.submit(net.attempt, agent, 'f', 'good foreground', 'game')
            assert foreground.result(timeout=3)['matched']
            assert not background.done(), 'Foreground waited for the whole recheck'
            assert ('f', 'good foreground') in judged
            # A second importer must wait rather than reset the foreground result.
            importer = pool.submit(net.progress.sync, 'game', force=True)
            time.sleep(.05)
            assert not importer.done()
        finally:
            compilation.set_result(None)
        assert background.result(timeout=5)
        importer.result(timeout=5)
    assert ('f', 'good saved f') not in judged
    assert ('g', 'good saved g') in judged
    assert (folder/'src/f.c').read_text() == 'good foreground\n'
    assert not net.progress.rechecking


def test_foreground_judge_rejects_a_file_edit_during_saved_recheck(project, monkeypatch):
    from concurrent.futures import Future, ThreadPoolExecutor
    from types import MethodType

    net, folder, judged = project
    ordinary_attempt = net.attempt
    monkeypatch.setattr(net, 'attempt', MethodType(RomNetwork.attempt, net))
    monkeypatch.setattr(net, '_attempt', ordinary_attempt)
    waiting, compilation = threading.Event(), Future()
    def checks(*args):
        waiting.set()
        yield 'f', {'matched_by': 'helper'}, 'src', 'good saved', 'f', ('compile', compilation)
    monkeypatch.setattr(saves, '_saved_checks', checks)
    (folder/'src').mkdir(exist_ok=True)
    path = folder/'src/f.c'
    path.write_text('good saved')
    agent, _ = net.local_agent('you')
    with ThreadPoolExecutor() as pool:
        background = pool.submit(net.progress.sync, 'game', force=True)
        try:
            assert waiting.wait(5)
            path.write_text('good newer contribution')
            foreground = pool.submit(net.attempt, agent, 'f', 'good stale', 'game')
            with pytest.raises(NetworkError, match='Saved files changed'):
                foreground.result(timeout=3)
            assert ('f', 'good stale') not in judged
        finally:
            compilation.set_result(None)
        background.result(timeout=5)
    assert path.read_text() == 'good newer contribution'
    assert not net.progress.rechecking


def test_failed_saved_judge_releases_the_recheck_gate(project, monkeypatch):
    net, folder, _ = project
    (folder/'src').mkdir(exist_ok=True)
    (folder/'src/f.c').write_text('good saved')
    with monkeypatch.context() as patch:
        def fail(*args, **kwargs):
            raise NetworkError('synthetic cancelled recheck')
        patch.setattr(saves, '_judge_saved', fail)
        with pytest.raises(NetworkError, match='synthetic cancelled recheck'):
            net.progress.sync('game', force=True)
    assert not net.progress.rechecking
    assert net.progress.sync('game', force=True)
    assert net._function('f', 'game')['status'] == 'matched'


def test_notes_written_during_recheck_are_published_even_without_source_changes(project, monkeypatch):
    from concurrent.futures import Future, ThreadPoolExecutor

    net, folder, _ = project
    waiting, compilation = threading.Event(), Future()
    def checks(*args):
        waiting.set()
        yield 'f', {'matched_by': 'helper'}, 'src', 'good saved', 'f', ('compile', compilation)
    monkeypatch.setattr(saves, '_saved_checks', checks)
    (folder/'src').mkdir(exist_ok=True)
    (folder/'src/f.c').write_text('good saved')
    agent, _ = net.local_agent('you')
    with ThreadPoolExecutor() as pool:
        background = pool.submit(net.progress.sync, 'game', force=True)
        try:
            assert waiting.wait(5)
            with net.progress.foreground():
                net.add_note(agent, 'game', 'Fresh foreground notes', 'g')
                net.progress.foreground_changed('game', 'g')
                with net.store.tx() as db:
                    db.execute("UPDATE context_versions SET header='/* foreground context */' WHERE project_id=(SELECT id FROM projects WHERE slug='game')")
                assert not net.progress.sync('game', force=True)
        finally:
            compilation.set_result(None)
        assert background.result(timeout=5)
    saved = saves.read_manifest(folder)
    assert any(note['text'] == 'Fresh foreground notes' for note in saved['notes'])
    assert any('foreground context' in path.read_text() for path in (folder/'include').glob('*.h'))
    assert not net.progress.sync('game', force=True)


def test_foreground_waits_until_saved_verification_evidence_is_installed(project, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from types import MethodType

    net, folder, _ = project
    ordinary_attempt = net.attempt
    monkeypatch.setattr(net, 'attempt', MethodType(RomNetwork.attempt, net))
    monkeypatch.setattr(net, '_attempt', ordinary_attempt)
    original_judge = saves._judge_saved
    entered, release = threading.Event(), threading.Event()
    def delayed(*args, **kwargs):
        entered.set()
        assert release.wait(5)
        return original_judge(*args, **kwargs)
    monkeypatch.setattr(saves, '_judge_saved', delayed)
    (folder/'src').mkdir(exist_ok=True)
    (folder/'src/f.c').write_text('good saved')
    agent, _ = net.local_agent('you')
    with ThreadPoolExecutor(2) as pool:
        background = pool.submit(net.progress.sync, 'game', force=True)
        try:
            assert entered.wait(5)
            foreground = pool.submit(net.attempt, agent, 'g', 'good foreground', 'game')
            time.sleep(.05)
            assert not foreground.done()
        finally:
            release.set()
        assert background.result(timeout=5)
        assert foreground.result(timeout=5)['matched']
    assert net._function('g', 'game')['matched_source'].strip() == 'good foreground'


def test_final_flush_reports_only_pending_projects_before_synchronizing(tmp_path,monkeypatch):
    from decompnet.app.engine import RomNetwork
    from decompnet.network import NetworkError
    net=RomNetwork(tmp_path/'flush.db',tmp_path)
    with net.store.tx() as db:
        db.executemany('INSERT INTO projects(slug,root,config) VALUES(?,?,?)',
                       [('first',str(tmp_path),'{}'),('second',str(tmp_path),'{}'),
                        ('untouched',str(tmp_path),'{}')])
        db.execute("INSERT INTO progress_dirty(project_id,token,functions) "
                   "SELECT id,'changed',1 FROM projects WHERE slug='first'")
    net.progress.failed['second'] = ((), 0)
    events=[]
    def sync(slug,**kwargs):
        events.append(('sync',slug))
        if slug=='first':raise NetworkError('blocked folder')
    monkeypatch.setattr(net.progress,'sync',sync)
    failures=net.progress.flush(notify=lambda slug:events.append(('notify',slug)))
    assert events==[('notify','first'),('sync','first'),('notify','second'),('sync','second')]
    assert failures=={'first':'blocked folder'}


def test_final_flush_saves_in_place_when_the_interpreter_is_exiting(tmp_path,monkeypatch):
    """An error report: at a quit, the pool refused the saves (\"cannot schedule new futures after interpreter shutdown\")
    and nothing was saved. Each project is now saved in place instead."""
    import concurrent.futures

    from decompnet.app.engine import RomNetwork
    net=RomNetwork(tmp_path/'flush.db',tmp_path)
    with net.store.tx() as db:
        db.executemany('INSERT INTO projects(slug,root,config) VALUES(?,?,?)',
                       [('first',str(tmp_path),'{}'),('second',str(tmp_path),'{}')])
        db.execute("INSERT INTO progress_dirty(project_id,token,functions) SELECT id,'changed',1 FROM projects")
    def refuse(*args,**kwargs):
        raise RuntimeError('cannot schedule new futures after interpreter shutdown')
    monkeypatch.setattr(concurrent.futures.ThreadPoolExecutor,'submit',refuse)
    saved=[]
    monkeypatch.setattr(net.progress,'sync',lambda slug,**kwargs:saved.append(slug))
    assert net.progress.flush()=={}
    assert sorted(saved)==['first','second']


def test_final_flush_skips_projects_with_acknowledged_progress(tmp_path,monkeypatch):
    from decompnet.app.engine import RomNetwork
    net=RomNetwork(tmp_path/'flush.db',tmp_path)
    with net.store.tx() as db:
        db.execute('INSERT INTO projects(slug,root,config) VALUES(?,?,?)',('saved',str(tmp_path),'{}'))
        pid=db.execute("SELECT id FROM projects WHERE slug='saved'").fetchone()[0]
        db.execute("INSERT INTO progress_state(project_id,disk,projected,updated_at,dirty_token) "
                   "VALUES(?,'{}','{}',0,'acknowledged')",(pid,))
        db.execute("INSERT INTO progress_dirty(project_id,token) VALUES(?,'acknowledged')",(pid,))
    monkeypatch.setattr(net.progress,'sync',lambda *args,**kwargs:pytest.fail('clean project was synchronized'))
    assert net.progress.flush()=={}


def test_scoped_judging_skips_imports_but_rejects_revision_changes(project, monkeypatch):
    net, *_ = project
    monkeypatch.setattr(net.progress, 'sync', lambda *a, **kw: pytest.fail('no project import'))
    with net.progress.judging('game', synchronize=False):
        net.progress.check_result()
        net.progress.revisions['game'] = net.progress.revisions.get('game', 0) + 1
        with pytest.raises(NetworkError, match='Progress changed'):
            net.progress.check_result()
    assert getattr(net.progress.local, 'judging', None) is None


def test_scoped_judging_keeps_saved_file_change_guard(project, monkeypatch):
    net, *_ = project
    monkeypatch.setattr(net.progress, 'sync', lambda *a, **kw: pytest.fail('no project import'))
    def changed(slug):
        raise NetworkError('Saved files changed during the recheck.')
    monkeypatch.setattr(net.progress, '_check_rechecking_files', changed)
    with net.progress.judging('game', synchronize=False):
        with pytest.raises(NetworkError, match='Saved files changed'):
            net.progress.check_result()


def test_first_sync_keeps_private_verified_header_bindings():
    from decompnet.app import progress, saves
    local = {"headers": {"": "common.h", "exact_match_1_2": "common_exact_match_1_2.h"},
             "function_headers": {"func_1": "exact_match_1_2"}}
    projected = {saves.MANIFEST: json.dumps(local), "include/common_exact_match_1_2.h": "typedef int s32;"}
    merged, pending = progress._initial_merge({"headers": {"": "common.h"}}, projected, {})
    assert merged["function_headers"] == local["function_headers"]
    assert pending["include/common_exact_match_1_2.h"] == "typedef int s32;"


@pytest.mark.parametrize('depth', [0, 2])
def test_waiting_verification_releases_recursive_project_lock_and_reloads_files(project, depth, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from contextlib import ExitStack

    from decompnet import request_timing
    net, folder, judged = project
    worker=net.progress
    manifest(folder,instructions='first external edit')
    waiting=threading.Event()
    slot=worker.verification_slot
    class Slot:
        def acquire(self, *, blocking):
            acquired=slot.acquire(blocking=blocking)
            if not acquired:waiting.set()
            return acquired
        def release(self):slot.release()
        def __enter__(self):
            waiting.set()
            slot.acquire()
        def __exit__(self,*args):slot.release()
    monkeypatch.setattr(worker,'verification_slot',Slot())
    lock=worker._project_lock('game')
    slot.acquire()
    def sync():
        with ExitStack() as stack,request_timing.capture() as metrics:
            for _ in range(depth):stack.enter_context(lock)
            result=worker.sync('game',force=True)
            return result,metrics
    with ThreadPoolExecutor(max_workers=1) as pool:
        future=pool.submit(sync)
        try:
            assert waiting.wait(2)
            acquired=lock.acquire(timeout=1)
            try:
                assert acquired,'Waiting for another project must not hold this project lock'
                assert not future.done() and not judged
                manifest(folder,instructions='newer external edit')
                (folder/'src').mkdir(exist_ok=True)
                (folder/'src/f.c').write_text('good newer source')
            finally:
                if acquired:lock.release()
        finally:slot.release()
        result,metrics=future.result(timeout=5)
    assert result and metrics['progress_verification_wait']>0
    assert net.cfg(net._project('game'))['instructions']=='newer external edit'
    assert judged==[('f','good newer source')]
    assert net._function('f','game')['matched_source']=='good newer source'
    assert not worker.sync('game',force=True)


@pytest.mark.parametrize('abort', ['cancel', 'pause'])
def test_verification_wait_is_cancellable_without_releasing_someone_elses_slot(project, monkeypatch, abort):
    from concurrent.futures import ThreadPoolExecutor
    net,folder,_=project
    worker=net.progress
    manifest(folder,instructions='external edit')
    waiting=threading.Event();cancel=threading.Event()
    slot=worker.verification_slot
    class Slot:
        def acquire(self, *, blocking):
            acquired=slot.acquire(blocking=blocking)
            if not acquired:waiting.set()
            return acquired
        def release(self):slot.release()
        def __enter__(self):
            waiting.set()
            slot.acquire()
        def __exit__(self,*args):slot.release()
    monkeypatch.setattr(worker,'verification_slot',Slot())
    class Log:
        def check_cancel(self):
            if cancel.is_set():raise RuntimeError('cancelled wait')
    slot.acquire()
    busy=[]
    def sync():
        try:return worker.sync('game',force=True,logger=Log())
        finally:busy.append(worker.applying)
    with ThreadPoolExecutor(max_workers=1) as pool:
        future=pool.submit(sync)
        try:
            assert waiting.wait(2)
            if abort=='pause':worker.pause('game')
            else:cancel.set()
            error,pattern=(NetworkError,'verification is paused') if abort=='pause' else (RuntimeError,'cancelled wait')
            with pytest.raises(error,match=pattern):future.result(timeout=2)
            assert not slot.acquire(blocking=False),'Cancellation must not release the active verifier slot'
        finally:slot.release()
    assert busy==[False]
    worker.resume('game')
    assert worker.sync('game',force=True)


@pytest.mark.parametrize('change', ['none', 'local', 'same-bytes'])
def test_cold_unchanged_progress_does_not_wait_for_another_projects_verifier(project, change):
    from concurrent.futures import ThreadPoolExecutor

    net,folder,judged=project
    if change=='local':
        with net.store.tx() as db:
            db.execute("UPDATE functions SET best_source='local draft',best_score=50 WHERE name='f'")
    elif change=='same-bytes':
        path=folder/saves.MANIFEST
        path.write_text(path.read_text())
    # A fresh app has the durable baseline but no acknowledged in-memory signature.
    worker=net.progress=Progress(net)
    worker.verification_slot.acquire()
    with ThreadPoolExecutor(max_workers=1) as pool:
        future=pool.submit(worker.sync,'game',force=True)
        try:
            result=future.result(timeout=2)
            assert result==(change=='local')
            assert not worker.verification_slot.acquire(blocking=False)
            assert not judged
            assert worker.signatures.get('game') is not None
            if change=='local':assert (folder/'best/f.c').read_text()=='local draft\n'
        finally:worker.verification_slot.release()
        future.result(timeout=5)
    assert not worker.sync('game',force=True)


def test_cold_changed_progress_still_waits_then_judges_latest_source(project,monkeypatch):
    from concurrent.futures import ThreadPoolExecutor

    net,folder,judged=project
    (folder/'src').mkdir(exist_ok=True)
    (folder/'src/f.c').write_text('good external source')
    worker=net.progress=Progress(net);slot=worker.verification_slot;waiting=threading.Event()
    class Slot:
        def acquire(self,*,blocking):
            acquired=slot.acquire(blocking=blocking)
            if not acquired:waiting.set()
            return acquired
        def release(self):slot.release()
    monkeypatch.setattr(worker,'verification_slot',Slot())
    slot.acquire()
    with ThreadPoolExecutor(max_workers=1) as pool:
        future=pool.submit(worker.sync,'game',force=True)
        try:
            assert waiting.wait(2)
            assert not future.done() and not judged
            (folder/'src/f.c').write_text('good newer external source')
        finally:slot.release()
        assert future.result(timeout=5)
    assert judged==[('f','good newer external source')]
    assert net._function('f','game')['matched_source']=='good newer external source'


def test_cold_noop_does_not_acknowledge_an_edit_arriving_after_snapshot(project,monkeypatch):
    net,folder,judged=project
    worker=net.progress=Progress(net)
    signature=worker._signature;calls=[]
    def racing_signature(path):
        calls.append(1)
        # Before final acknowledgement: the initial read and its stability check
        # both saw the old files. This new source must be found next time.
        if len(calls)==4:
            (folder/'src').mkdir(exist_ok=True)
            (folder/'src/f.c').write_text('good racing source')
        return signature(path)
    monkeypatch.setattr(worker,'_signature',racing_signature)
    assert not worker.sync('game',force=True)
    assert 'game' not in worker.signatures and not judged
    assert worker.sync('game',force=True)
    assert judged==[('f','good racing source')]


@pytest.mark.parametrize('local_change', [False,True])
def test_cold_project_file_baseline_uses_its_owner_without_verifier(project,monkeypatch,local_change):
    from concurrent.futures import ThreadPoolExecutor

    from decompnet.app.agents import SCHEMA
    from tests.test_project_database_migration import close
    net,folder,_=project
    root=folder.parent.parent
    with net.store.tx() as db:
        for sql in SCHEMA:db.execute(sql)
    close(net)
    net=RomNetwork(root/'app.db',root,project_databases=True)
    store=net.project_store('game')
    try:
        if local_change:
            with store.tx() as db:
                db.execute("UPDATE functions SET best_source='local project draft',best_score=50 WHERE name='f'")
        monkeypatch.setattr(net,'attempt',lambda *a,**k:pytest.fail('unchanged files must not be rejudged'))
        slot=net.progress.verification_slot;slot.acquire()
        with ThreadPoolExecutor(max_workers=1) as pool:
            future=pool.submit(net.progress.sync,'game',force=True)
            try:
                assert future.result(timeout=2)==local_change
                assert not slot.acquire(blocking=False)
            finally:slot.release()
            future.result(timeout=5)
        assert not net.progress.sync('game',force=True)
        if local_change:assert (folder/'best/f.c').read_text()=='local project draft\n'
    finally:close(net)


def test_saved_import_reports_request_phases_without_changing_verdict(project):
    from decompnet import request_timing
    net,folder,judged=project
    (folder/'src').mkdir(exist_ok=True)
    (folder/'src/f.c').write_text('good imported source')
    with request_timing.capture() as metrics:
        assert net.progress.sync('game',force=True)
    assert judged==[('f','good imported source')]
    for phase in ('progress_stat','progress_files','progress_manifest','progress_render','progress_import','progress_saved_judge','progress_publish'):
        assert metrics[phase]>0
        assert metrics[phase]<=metrics['progress_sync']
    assert request_timing._current.get() is None


@pytest.mark.parametrize('transport', ['direct','mcp'])
@pytest.mark.parametrize('tool', ['compile_and_diff','compile_patch','compile_variants','compile_family','try_local_repairs',
                                  'add_note','release_function',
                                  'claim_readable','polish_function','make_readable'])
def test_tool_entry_uses_foreground_lane_during_saved_verification(project,monkeypatch,tool,transport):
    from concurrent.futures import Future, ThreadPoolExecutor
    from types import MethodType

    from decompnet.app import tools
    net,folder,judged=project
    ordinary_attempt=net.attempt
    monkeypatch.setattr(net,'attempt',MethodType(RomNetwork.attempt,net))
    monkeypatch.setattr(net,'_attempt',ordinary_attempt)
    waiting,compilation=threading.Event(),Future()
    def checks(*args):
        waiting.set()
        yield 'f',{'matched_by':'helper'},'src','good saved','f',('compile',compilation)
    monkeypatch.setattr(saves,'_saved_checks',checks)
    (folder/'src').mkdir(exist_ok=True);(folder/'src/f.c').write_text('good saved')
    agent,_=net.local_agent('you')
    def dispatch(net,agent,slug,name,args,**kwargs):
        # Real _dispatch resolves named inputs through _project before its handler.
        net._project(slug)
        if name in {'add_note','release_function'}:
            net.add_note(agent,slug,'fresh foreground findings','g')
            return 'findings saved'
        assert net.attempt(agent,'f','good foreground',slug)['matched']
        return 'judged foreground'
    monkeypatch.setattr(tools,'_dispatch',dispatch)
    arguments={'function':'f',**{
        'compile_and_diff':{'source':'good foreground'},
        'compile_patch':{'revision':'synthetic','old':'saved','new':'foreground'},
        'compile_variants':{'revision':'synthetic','patches':[]},
        'compile_family':{'revision':'synthetic','family':'signedness'},
        'try_local_repairs':{'revision':'synthetic','families':['signedness']},
        'add_note':{'text':'fresh foreground findings'},
        'release_function':{'notes':'fresh foreground findings'},
        'claim_readable':{}, 'polish_function':{'comment':'Describe the function.'},
        'make_readable':{'source':'good foreground'}}[tool]}
    def invoke():return tools.call(net,agent,'game',tool,arguments)
    if transport=='mcp':
        import anyio
        from mcp.server.mcpserver import Context
        monkeypatch.setattr(Context,'headers',property(lambda self:{}))
        server=tools.build_mcp(net,lambda ctx:(agent,'game'))
        async def request():return await server.call_tool(tool,arguments)
        def invoke():return anyio.run(request)
    with ThreadPoolExecutor(2) as pool:
        background=pool.submit(net.progress.sync,'game',force=True)
        try:
            assert waiting.wait(5)
            foreground=pool.submit(invoke)
            expected='findings saved' if tool in {'add_note','release_function'} else 'judged foreground'
            assert expected in str(foreground.result(timeout=2))
            assert not background.done()
        finally:compilation.set_result(None)
        assert background.result(timeout=5)
    assert not getattr(net.progress.local,'foreground',False)
    if tool in {'add_note','release_function'}:
        saved=saves.read_manifest(folder)
        assert any(n['text']=='fresh foreground findings' for n in saved['notes'])
    else:
        assert judged==[('f','good foreground')]
        assert (folder/'src/f.c').read_text()=='good foreground\n'


def test_tool_foreground_scope_resets_on_dispatch_error_and_keeps_sync_outside_rechecks(project,monkeypatch):
    from decompnet.app import tools
    net,folder,judged=project
    (folder/'src').mkdir(exist_ok=True);(folder/'src/f.c').write_text('good external import')
    agent,_=net.local_agent('you')
    def dispatch(*args):
        assert judged==[('f','good external import')]
        raise NetworkError('synthetic tool failure')
    monkeypatch.setattr(tools,'_dispatch',dispatch)
    # (a work tool that isn't a compile reads the whole folder first; a compile reads only what its judge does)
    with pytest.raises(NetworkError,match='synthetic tool failure'):
        tools._invoke(net,agent,'game','share_knowledge',{'function':'f'})
    assert not getattr(net.progress.local,'foreground',False)


@pytest.mark.parametrize('tool,args', [('compile_and_diff',{}),('compile_family',{}),('try_local_repairs',{}),
                                     ('release_function',{'needs':'g'}),
                                     ('release_function',{'not_c':True}),('edit_context',{})])
def test_tool_entry_waits_for_unready_evidence_and_keeps_other_mutations_serialized(project,monkeypatch,tool,args):
    from concurrent.futures import ThreadPoolExecutor, TimeoutError

    from decompnet.app import tools
    from decompnet.app.progress import _Recheck
    net,folder,_=project;worker=net.progress
    agent,_=net.local_agent('you')
    active=_Recheck(folder,worker._signature(folder),ready=tool not in {'compile_and_diff', 'compile_family', 'try_local_repairs'})
    worker.rechecking['game']=active
    dispatched=[]
    monkeypatch.setattr(tools,'_dispatch',lambda *a:dispatched.append(1) or 'finished')
    with ThreadPoolExecutor(1) as pool:
        future=pool.submit(tools._invoke,net,agent,'game',tool,{'function':'f',**args})
        try:
            with pytest.raises(TimeoutError):future.result(timeout=.15)
            assert not dispatched
        finally:
            with worker._project_lock('game'):worker.rechecking.pop('game',None)
        assert future.result(timeout=3)=='finished'


@pytest.mark.parametrize('tool', ['compile_and_diff', 'compile_family', 'try_local_repairs'])
def test_tool_entry_rejects_saved_file_edit_during_recheck_before_dispatch(project,monkeypatch,tool):
    from decompnet.app import tools
    from decompnet.app.progress import _Recheck
    net,folder,_=project;worker=net.progress
    agent,_=net.local_agent('you')
    worker.rechecking['game']=_Recheck(folder,worker._signature(folder),ready=True)
    (folder/'src').mkdir(exist_ok=True);(folder/'src/f.c').write_text('changed during recheck')
    monkeypatch.setattr(tools,'_dispatch',lambda *a:pytest.fail('stale imported context reached tool'))
    try:
        with pytest.raises(NetworkError,match='Saved files changed during the recheck'):
            tools._invoke(net,agent,'game',tool,{'function':'f'})
    finally:worker.rechecking.pop('game',None)
    assert not getattr(worker.local,'foreground',False)


@pytest.mark.parametrize('mode', ['project', 'missing-fingerprint', 'missing-context'])
def test_no_saved_judging_work_never_waits_for_unrelated_verifier(project, monkeypatch, mode):
    from concurrent.futures import ThreadPoolExecutor

    net, folder, judged = project
    cfg = json.loads(net._project('game')['config'])
    if mode == 'project':
        cfg['kind'] = 'project'
    elif mode == 'missing-fingerprint':
        cfg.pop('rom')
    with net.store.tx() as db:
        db.execute('UPDATE projects SET config=?', (json.dumps(cfg),))
        if mode == 'missing-context':
            db.execute('DELETE FROM context_versions')
    worker = net.progress
    def forbidden(*args):
        raise AssertionError('No saved verification work should enter _sync')
    monkeypatch.setattr(worker, '_sync', forbidden)
    worker.verification_slot.acquire()
    with ThreadPoolExecutor(1) as pool:
        future = pool.submit(worker.sync, 'game', force=True)
        try:
            assert future.result(timeout=2) is False
            assert not worker.verification_slot.acquire(blocking=False)
            assert not judged
        finally:
            worker.verification_slot.release()
        future.result(timeout=5)


@pytest.mark.parametrize('stale', [False, True])
@pytest.mark.parametrize('depth', [0, 2])
def test_queued_foreground_uses_recheck_inputs_when_they_become_ready(project, monkeypatch, stale, depth):
    from concurrent.futures import ThreadPoolExecutor
    from contextlib import ExitStack

    from decompnet.app.progress import _Recheck
    net, folder, judged = project
    worker = net.progress
    manifest(folder, instructions='external edit before admission')
    waiting = threading.Event()
    slot = worker.verification_slot
    class Slot:
        def acquire(self, *, blocking):
            acquired = slot.acquire(blocking=blocking)
            if not acquired:waiting.set()
            return acquired
        def release(self):slot.release()
    monkeypatch.setattr(worker, 'verification_slot', Slot())
    lock = worker._project_lock('game')
    def synchronize():
        with ExitStack() as stack, worker.foreground():
            for _ in range(depth):stack.enter_context(lock)
            return worker.sync('game', force=True)
    slot.acquire()
    with ThreadPoolExecutor(1) as pool:
        future = pool.submit(synchronize)
        try:
            if not waiting.wait(2):
                assert not future.done(), future.result(timeout=1)
                raise AssertionError("admission not reached")
            # A verifier overtakes the waiter while Condition.wait releases all
            # recursive acquisitions. Only its committed, ready inputs qualify.
            with lock:
                active = _Recheck(folder, worker._signature(folder), ready=False)
                worker.rechecking['game'] = active
                worker._activity('game', phase='Preparing saved verification', done=0, total=100)
                waiting.clear()
            assert waiting.wait(2), 'Queued work must still wait before evidence is ready'
            assert not future.done()
            with lock:
                active.ready = True
                worker._activity('game', phase='Judging saved code', done=1, total=100)
                if stale:manifest(folder, instructions='racing disk edit')
            if stale:
                with pytest.raises(NetworkError, match='Saved files changed'):
                    future.result(timeout=2)
            else:
                assert future.result(timeout=2) is False
            assert not slot.acquire(blocking=False), 'The active verifier still owns its slot'
            assert worker.status('game')['phase'] == 'Judging saved code'
            assert not judged and worker.rechecking['game'] is active
        finally:
            with lock:worker.rechecking.pop('game', None)
            slot.release()


def test_slow_verification_wait_reports_actual_owner_phase_and_clears_owner(project, monkeypatch, caplog):
    net, _, _ = project
    worker = net.progress
    # Two independent project locks, with no compiler or live project required.
    clock = [0.]
    monkeypatch.setattr('decompnet.app.progress.time.monotonic', lambda: clock[0])
    class Slot:
        available = False
        def acquire(self, *, blocking):
            clock[0] += 6
            return self.available
        def release(self):self.available = True
    slot = Slot()
    monkeypatch.setattr(worker, 'verification_slot', slot)
    worker.verification_holders['other'] = {'lease': object(), 'since': 0., 'thread': 'other-thread',
                                            'phase': 'Verification admitted', 'phase_started': 0.}
    worker._activity('other', phase='Preparing saved verification')
    worker.verification_holders['other']['phase'] = 'Preparing saved verification'
    class Condition:
        def __init__(self, lock):pass
        def wait(self, *, timeout):
            worker.verification_holders.pop('other')
            slot.available = True
    monkeypatch.setattr('decompnet.app.progress.threading.Condition', Condition)
    with worker._project_lock('game'), caplog.at_level('WARNING'):
        with worker._verification('game') as acquired:
            assert acquired and worker.verification_owner[0] == 'game'
    assert worker.verification_owner is None
    assert 'owner=other' in caplog.text and 'phase=Preparing saved verification' in caplog.text
    assert 'wait=6.000s' in caplog.text


def test_local_verified_profile_publication_does_not_restart_rechecking(project, monkeypatch):
    net, folder, judged = project
    pid = net.project_row('game')['id']
    # A local deep-search result and its private header arrive after the last
    # disk snapshot, while an external metadata edit triggers a merge.
    with net.store.tx() as db:
        db.execute("UPDATE functions SET status='matched',matched_source='good local',best_source='good local',"
                   "best_score=0,unit='verified' WHERE name='f'")
        db.execute("INSERT INTO context_versions(project_id,version,header,created_at,unit) "
                   "VALUES(?,2,'verified private header',0,'verified')", (pid,))
    manifest(folder, instructions='updated notes')
    old_judge = net.progress._judge_saved

    def observe(*args, **kwargs):
        assert net._function('f', 'game')['status'] == 'matched'
        assert not kwargs['judge_code']
        return old_judge(*args, **kwargs)

    monkeypatch.setattr(net.progress, '_judge_saved', observe)
    assert net.progress.sync('game', force=True)
    assert judged == []
    assert net._function('f', 'game')['status'] == 'matched'
    assert not net.progress.sync('game', force=True)


@pytest.mark.parametrize('export_fails', [False, True])
def test_finished_saved_judge_releases_lane_before_export_and_preserves_next_owner(project, monkeypatch, export_fails):
    from concurrent.futures import ThreadPoolExecutor
    net, folder, judged = project
    worker = net.progress
    (folder/'src').mkdir(exist_ok=True)
    (folder/'src/f.c').write_text('good imported source')
    exporting, finish = threading.Event(), threading.Event()
    activity = worker._activity
    def report(slug, **fields):
        activity(slug, **fields)
        if fields.get('phase') == 'Saving verified progress':
            exporting.set()
            assert finish.wait(3)
            if export_fails:raise RuntimeError('Synthetic export failure')
    monkeypatch.setattr(worker, '_activity', report)
    with ThreadPoolExecutor(1) as pool:
        future = pool.submit(worker.sync, 'game', force=True)
        try:
            assert exporting.wait(3)
            assert judged == [('f', 'good imported source')]
            assert worker.verification_owner is None
            with worker._project_lock('other'):
                with worker._verification('other') as acquired:
                    assert acquired
                    finish.set()
                    if export_fails:
                        with pytest.raises(RuntimeError, match='Synthetic export failure'):future.result(timeout=3)
                    else:assert future.result(timeout=3)
                    assert worker.verification_owner[0] == 'other'
                    assert not worker.verification_slot.acquire(blocking=False)
        finally:finish.set()
    assert worker.verification_owner is None
    assert worker.verification_slot.acquire(blocking=False)
    worker.verification_slot.release()
    assert net.project_store('game').one("SELECT matched_source FROM functions WHERE name='f'")[0] == 'good imported source'


@pytest.mark.parametrize('changed', [False, True])
def test_permuter_uses_database_reads_without_tree_sync_and_keeps_result_guard(project, monkeypatch, changed):
    from decompnet.app import experiment_evidence
    from decompnet.app.permute import Permuter
    net, *_ = project
    proj = net.project_row('game')
    monkeypatch.setattr(net.progress, 'sync', lambda *a, **kw:pytest.fail('per-candidate tree sync'))
    def measured(*args):
        assert net.progress.viewing
        assert net.project_row('game')['id'] == proj['id']
        assert net.progress.local.judging[0] == 'game'
        if changed:net.progress.revisions['game'] = net.progress.revisions.get('game',0)+1
        net.progress.check_result()
        return 1
    monkeypatch.setattr(experiment_evidence, 'measured', measured)
    if changed:
        with pytest.raises(NetworkError, match='Progress changed'):
            Permuter(net)._score(None, proj, None, '', 1, None)
    else:assert Permuter(net)._score(None, proj, None, '', 1, None) == 1
    assert not net.progress.viewing and net.progress.local.judging is None


def test_permuter_keeps_saved_file_recheck_guard(project, monkeypatch):
    from decompnet.app import experiment_evidence
    from decompnet.app.permute import Permuter
    net, *_ = project
    proj = net.project_row('game')
    def changed(slug):raise NetworkError('Saved files changed during the recheck.')
    monkeypatch.setattr(net.progress, '_check_rechecking_files', changed)
    monkeypatch.setattr(experiment_evidence, 'measured', lambda *args:net.progress.check_result())
    with pytest.raises(NetworkError, match='Saved files changed'):
        Permuter(net)._score(None, proj, None, '', 1, None)
    assert not net.progress.viewing and net.progress.local.judging is None


def test_deep_history_priming_does_not_sync_the_tree_per_candidate(project, monkeypatch):
    from decompnet.app import agent_tokens, deep_permuter
    from tests.test_deep_permuter import Log
    net, *_ = project
    proj = net.project_row('game')
    fn = net.store.one('SELECT * FROM functions WHERE project_id=? LIMIT 1', proj['id'])
    search = deep_permuter.Search(net, 1, 10, Log(), fn)
    monkeypatch.setattr(net.progress, 'sync', lambda *a, **kw:pytest.fail('history priming synchronized files'))
    monkeypatch.setattr(search, '_recent_key', lambda *a:('revision','key'))
    def scope(*args):
        assert net.progress.viewing
        assert net.project_row('game')['id'] == proj['id']
        return 'scope'
    monkeypatch.setattr(agent_tokens, 'target_scope', scope)
    search._prime_trials(None, proj, fn, ['int f(void){return 1;}'], None)
    assert search._primed_scopes[('revision','key')] == 'scope'
    assert not net.progress.viewing


def test_deep_policy_reads_around_the_judge_do_not_sync_saved_files(project, monkeypatch):
    from decompnet.app import deep_permuter
    from tests.test_deep_permuter import Log
    net, *_ = project
    proj = net.project_row('game')
    fn = net.store.one('SELECT * FROM functions WHERE project_id=? LIMIT 1', proj['id'])
    search = deep_permuter.Search(net, 1, 10, Log(), fn)
    monkeypatch.setattr(net.progress, 'sync', lambda *a, **kw:pytest.fail('policy read synchronized files'))
    def score(*args):
        assert net.progress.viewing
        assert net.project_row('game')['id'] == proj['id']
        return 1
    monkeypatch.setattr(search, '_score_current', score)
    assert search._score(None, proj, fn, fn['best_source'], 1, None) == 1
    assert not net.progress.viewing and search._ahead_current is None


@pytest.mark.parametrize('change', ['none', 'source', 'rollback', 'settings', 'external'])
def test_publication_prepares_without_recursive_lock_and_revalidates_receipt(project, monkeypatch, change):
    from concurrent.futures import ThreadPoolExecutor
    from concurrent.futures import TimeoutError as FutureTimeout

    net, folder, _ = project
    with net.store.tx() as db:
        db.execute("UPDATE functions SET best_source='good prepared',best_score=10 WHERE name='f'")
    prepared, release = threading.Event(), threading.Event()
    render = saves._render_partial
    calls = []
    readme = saves._write_readme
    def write_readme(*args, **kwargs):
        assert threading.current_thread().name != 'saved-render-game', 'Read-only preparation wrote README'
        return readme(*args, **kwargs)
    monkeypatch.setattr(saves, '_write_readme', write_readme)
    def held(*args, **kwargs):
        result = render(*args, **kwargs)
        calls.append(kwargs)
        if len(calls) == 1:
            prepared.set()
            assert release.wait(5), 'test did not release prepared render'
        return result
    monkeypatch.setattr(saves, '_render_partial', held)
    def publish():
        # Exercise the caller's outer recursive acquisitions, not just sync's own.
        with net.progress._project_lock('game'), net.progress._project_lock('game'):
            return net.progress.sync('game', force=True)
    def foreground():
        with net.progress.foreground(), net.progress.batch('game'):
            if change == 'source':
                with net.store.tx() as db:
                    db.execute("UPDATE functions SET best_source='good newer' WHERE name='f'")
            elif change == 'rollback':
                try:
                    with net.store.tx() as db:
                        db.execute("UPDATE functions SET best_source='uncommitted' WHERE name='f'")
                        raise ValueError('rollback')
                except ValueError:pass
            elif change == 'settings':
                proj=net.project_row('game');cfg=json.loads(proj['config']);cfg['instructions']='new settings'
                with net.store.tx() as db:db.execute('UPDATE projects SET config=? WHERE id=?',(json.dumps(cfg),proj['id']))
    with ThreadPoolExecutor(max_workers=2) as pool:
        pending=pool.submit(publish)
        assert prepared.wait(3)
        blocked=False
        try:
            if change == 'external':
                manifest(folder,instructions='external edit')
                edit=pool.submit(net.progress.sync,'game',force=True)
            else:edit=pool.submit(foreground)
            try:
                edit.result(timeout=2)
                published_manifest=(folder/saves.MANIFEST).read_bytes()
            except FutureTimeout:blocked=True
        finally:release.set()
        result=pending.result(timeout=5)
        if blocked:edit.result(timeout=5)
    assert not blocked, 'Foreground work waited for publication rendering while the project lock was held'
    assert not net.progress.rendering
    if change in ('source','settings','external'):
        assert result is False, 'A stale prepared render must not publish or acknowledge newer work'
        if change != 'external':
            assert not (folder/'best/f.c').exists()
            assert net.progress._dirty(net.store.one("SELECT id FROM projects WHERE slug='game'")[0]).token != net.progress._state(net.store.one("SELECT id FROM projects WHERE slug='game'")[0]).dirty_token
        net.progress.sync('game',force=True)
    else:assert result is True
    if change == 'source':assert (folder/'best/f.c').read_text()=='good newer\n'
    elif change != 'external':assert (folder/'best/f.c').read_text()=='good prepared\n'
    data=json.loads((folder/saves.MANIFEST).read_text())
    if change=='settings':assert data['instructions']=='new settings'
    if change=='external':
        assert data['instructions']=='external edit'
        assert (folder/saves.MANIFEST).read_bytes()==published_manifest
    assert all(call['write_readme'] is False for call in calls)


def test_failed_readonly_publication_preserves_error_and_pending_work(project, monkeypatch):
    net, folder, _ = project
    with net.store.tx() as db:
        db.execute("UPDATE functions SET best_source='good pending',best_score=10 WHERE name='f'")
    before=(folder/saves.MANIFEST).read_bytes()
    def failed(*args, **kwargs):raise NetworkError('Synthetic render failure.')
    monkeypatch.setattr(saves,'_render_partial',failed)
    with pytest.raises(NetworkError,match='Synthetic render failure'):
        net.progress.sync('game',force=True)
    assert (folder/saves.MANIFEST).read_bytes()==before
    assert not (folder/'best/f.c').exists()
    assert net.progress._dirty(net.store.one("SELECT id FROM projects WHERE slug='game'")[0]).functions
    assert not net.progress.rendering


def test_stale_render_failure_cannot_replace_newer_publication_state(project, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    net, folder, _ = project
    with net.store.tx() as db:
        db.execute("UPDATE functions SET best_source='good pending',best_score=10 WHERE name='f'")
    prepared, release=threading.Event(),threading.Event()
    before=(folder/saves.MANIFEST).read_bytes()
    def failed(*args, **kwargs):
        prepared.set()
        assert release.wait(5)
        raise NetworkError('Removed input from an obsolete render.')
    monkeypatch.setattr(saves,'_render_partial',failed)
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending=pool.submit(net.progress.sync,'game',force=True)
        assert prepared.wait(3)
        try:
            with net.progress.foreground(), net.progress.batch('game'):
                with net.store.tx() as db:
                    db.execute("UPDATE functions SET best_source='good replacement' WHERE name='f'")
        finally:release.set()
        assert pending.result(timeout=5) is False
    assert 'game' not in net.progress.errors
    assert (folder/saves.MANIFEST).read_bytes()==before
    assert not net.progress.rendering


def test_pause_during_publication_preparation_prevents_file_writes(project, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    net, folder, _=project
    with net.store.tx() as db:
        db.execute("UPDATE functions SET best_source='good pending',best_score=10 WHERE name='f'")
    prepared,release=threading.Event(),threading.Event()
    before=(folder/saves.MANIFEST).read_bytes();render=saves._render_partial
    def held(*args, **kwargs):
        result=render(*args, **kwargs);prepared.set()
        assert release.wait(5)
        return result
    monkeypatch.setattr(saves,'_render_partial',held)
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending=pool.submit(net.progress.sync,'game',force=True)
        assert prepared.wait(3)
        try:net.progress.pause('game')
        finally:release.set()
        with pytest.raises(NetworkError,match='paused'):pending.result(timeout=5)
    assert (folder/saves.MANIFEST).read_bytes()==before
    assert not (folder/'best/f.c').exists()
    assert not net.progress.rendering


def test_explicit_publication_waiter_captures_completed_files(project, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from concurrent.futures import TimeoutError as FutureTimeout
    net,folder,_=project
    with net.store.tx() as db:
        db.execute("UPDATE functions SET best_source='good pending',best_score=10 WHERE name='f'")
    prepared,release=threading.Event(),threading.Event();render=saves._render_partial
    def held(*args, **kwargs):
        result=render(*args, **kwargs);prepared.set();assert release.wait(5);return result
    monkeypatch.setattr(saves,'_render_partial',held)
    with ThreadPoolExecutor(max_workers=2) as pool:
        publisher=pool.submit(net.progress.sync,'game',force=True);assert prepared.wait(3)
        waiter=pool.submit(net.progress.sync,'game',force=True)
        try:
            with pytest.raises(FutureTimeout):waiter.result(timeout=.05)
            assert not (folder/'best/f.c').exists()
        finally:release.set()
        assert publisher.result(timeout=5)
        assert waiter.result(timeout=5) is False
    assert (folder/'best/f.c').read_text()=='good pending\n'


def test_render_cancellation_survives_a_newer_dirty_generation(project, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    net,folder,_=project
    with net.store.tx() as db:
        db.execute("UPDATE functions SET best_source='good pending',best_score=10 WHERE name='f'")
    prepared,release=threading.Event(),threading.Event()
    before=(folder/saves.MANIFEST).read_bytes()
    def cancelled(*args, **kwargs):
        prepared.set();assert release.wait(5);raise RuntimeError('Synthetic cancellation.')
    monkeypatch.setattr(saves,'_render_partial',cancelled)
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending=pool.submit(net.progress.sync,'game',force=True);assert prepared.wait(3)
        try:
            with net.progress.foreground(),net.progress.batch('game'):
                with net.store.tx() as db:db.execute("UPDATE functions SET best_source='good replacement' WHERE name='f'")
        finally:release.set()
        with pytest.raises(RuntimeError,match='Synthetic cancellation'):pending.result(timeout=5)
    assert (folder/saves.MANIFEST).read_bytes()==before
    assert not net.progress.rendering


def test_publication_does_not_defer_import_from_new_progress_destination(project, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    net,folder,_=project
    with net.store.tx() as db:
        db.execute("UPDATE functions SET best_source='good pending',best_score=10 WHERE name='f'")
    prepared,release=threading.Event(),threading.Event();render=saves._render_partial
    def held(*args, **kwargs):
        result=render(*args, **kwargs)
        if not prepared.is_set():
            prepared.set();assert release.wait(5)
        return result
    monkeypatch.setattr(saves,'_render_partial',held)
    before=(folder/saves.MANIFEST).read_bytes()
    destination=folder.parent/'new-progress';shutil.copytree(folder,destination)
    manifest(destination,instructions='destination contribution')
    def change_destination():
        with net.progress.foreground(),net.progress.batch('game'):
            proj=net.store.one("SELECT * FROM projects WHERE slug='game'")
            cfg=json.loads(proj['config']);cfg['progress_folder']=str(destination)
            with net.store.tx() as db:db.execute('UPDATE projects SET config=? WHERE id=?',(json.dumps(cfg),proj['id']))
    with ThreadPoolExecutor(max_workers=2) as pool:
        pending=pool.submit(net.progress.sync,'game',force=True);assert prepared.wait(3)
        try:pool.submit(change_destination).result(timeout=3)
        finally:release.set()
        assert pending.result(timeout=5) is False
    assert (folder/saves.MANIFEST).read_bytes()==before
    assert net.cfg(net.store.one("SELECT * FROM projects WHERE slug='game'"))['instructions']=='destination contribution'
    assert json.loads((destination/saves.MANIFEST).read_text())['instructions']=='destination contribution'


@pytest.mark.parametrize('race',['none','settings','foreground_match','cancel'])
@pytest.mark.parametrize('prefetched',[True,False])
def test_stale_saved_compile_retries_without_holding_project_lock(project,monkeypatch,race,prefetched):
    from concurrent.futures import Future, ThreadPoolExecutor

    net,folder,judged=project
    waiting,release=threading.Event(),threading.Event()
    calls=[]
    def compile(proj,header,text,fn):
        calls.append(net._compile_snapshot(proj,fn,header,text))
        if len(calls)==1:
            waiting.set()
            assert release.wait(5)
        return SimpleNamespace(snapshot=net._compile_snapshot(proj,fn,header,text))
    monkeypatch.setattr(net,'_compile',compile)
    original=net.attempt
    def attempt(agent,name,text,slug):
        fn=net._function(name,slug);proj=net.project_row(slug);ctx=net._context(proj['id'],fn['unit'])
        result=net._attempt_compilation(proj,ctx['header'],text,fn)
        assert result.snapshot==net._compile_snapshot(proj,fn,ctx['header'],text), 'Stale compiler result reached the judge'
        return original(agent,name,text,slug)
    monkeypatch.setattr(net,'attempt',attempt)
    def checks(net,proj,folder,files,by_name,by_vram,saved,judge_code,check_cancel,verifying=(),rejudge_best=()):
        ready=Future();ready.set_result(None)
        for name in saved:
            yield name,saved[name],'src',files['src/'+name+'.c'],name,('stale snapshot',ready) if prefetched else None
    monkeypatch.setattr(saves,'_saved_checks',checks)
    (folder/'src').mkdir(exist_ok=True);(folder/'src/f.c').write_text('good saved f')
    def read_or_edit():
        with net.progress.foreground():
            net.progress.sync('game',force=True)
            if race=='settings':
                proj=net.project_row('game');cfg=json.loads(proj['config']);cfg['instructions']='concurrent setting'
                with net.store.tx() as db:db.execute('UPDATE projects SET config=? WHERE id=?',(json.dumps(cfg),proj['id']))
            elif race=='foreground_match':
                with net.progress._project_lock('game'):
                    original(net.local_agent('foreground')[0],'f','good foreground','game')
                    net.progress.foreground_changed('game','f')
            elif race=='cancel':net.progress.pause('game')
    with ThreadPoolExecutor(2) as pool:
        pending=pool.submit(net.progress.sync,'game',force=True)
        try:
            assert waiting.wait(3)
            other=pool.submit(read_or_edit)
            other.result(timeout=2)
        finally:release.set()
        if race=='cancel':
            with pytest.raises(NetworkError,match='paused'):pending.result(timeout=5)
        else:pending.result(timeout=5)
    assert len(calls)==(2 if race=='settings' else 1)
    if race=='foreground_match':assert net._function('f','game')['matched_source']=='good foreground'
    elif race!='cancel':assert ('f','good saved f') in judged
    assert not net.progress.rechecking


@pytest.mark.parametrize('cancel',[False,True])
def test_saved_autopilot_claim_wait_leaves_project_lock_available(project,monkeypatch,cancel):
    from concurrent.futures import ThreadPoolExecutor
    from types import MethodType

    net,folder,_=project;waiting=threading.Event();stopped=threading.Event()
    def report(_):pass
    def check_cancel():
        if stopped.is_set():raise RuntimeError('Synthetic stop')
    report.check_cancel=check_cancel
    autopilot=net.local_agent('autopilot')[0]
    real_yield=MethodType(RomNetwork._yield_autopilot,net)
    def wait(function,slug,**kwargs):
        if not getattr(net._compile_ahead_local,'strict',False):waiting.set()
        return real_yield(function,slug,**kwargs)
    monkeypatch.setattr(net,'_yield_autopilot',wait)
    original=net.attempt
    def attempt(agent,name,text,slug):
        net._yield_autopilot(name,slug)
        return original(agent,name,text,slug)
    monkeypatch.setattr(net,'attempt',attempt)
    fn=net._function('f','game')
    def checks(*args):
        with net.store.tx() as db:db.execute('INSERT INTO claims VALUES(?,?,?,?)',(fn['id'],autopilot.id,time.time(),time.time()+60))
        yield 'f',{'vram':fn['vram'],'matched_by':'synthetic'},'src','good saved','f',None
    monkeypatch.setattr(saves,'_saved_checks',checks)
    def run():
        net.progress.local.busy=True
        try:return saves._judge_saved(net,'game',folder,{}, {'f':fn},{'f':{'vram':fn['vram'],'matched_by':'synthetic'}},report,files={'src/f.c':'good saved'})
        finally:net.progress.local.busy=False
    def finish_autopilot():
        if cancel:
            stopped.set()
            return
        with net.progress._project_lock('game'),net.store.tx() as db:
            db.execute('DELETE FROM claims WHERE agent_id=?',(autopilot.id,))
    with ThreadPoolExecutor(2) as pool:
        pending=pool.submit(run)
        try:
            assert waiting.wait(3)
            pool.submit(finish_autopilot).result(timeout=2)
        finally:
            # A baseline failure must not leave a 20s owned-claim wait behind.
            with net.store.tx() as db:db.execute('DELETE FROM claims WHERE agent_id=?',(autopilot.id,))
        if cancel:
            with pytest.raises(RuntimeError,match='Synthetic stop'):pending.result(timeout=2)
        else:assert pending.result(timeout=5)['matched']==1


@pytest.mark.parametrize('change', ['none', 'external', 'cancel'])
def test_publication_waiter_scans_once_per_renderer(project, monkeypatch, change):
    from concurrent.futures import ThreadPoolExecutor
    net, folder, judged = project
    worker = net.progress
    (folder/'src').mkdir(exist_ok=True)
    with net.store.tx() as db:
        db.execute("UPDATE functions SET best_source='good pending',best_score=10 WHERE name='f'")
    prepared, release = threading.Event(), threading.Event()
    polls = []
    scans = []
    render = saves._render_partial
    signature = worker._signature
    def held(*args, **kwargs):
        result = render(*args, **kwargs)
        prepared.set()
        assert release.wait(5)
        return result
    def traced(path):
        if threading.current_thread().name == 'publication-waiter':scans.append(1)
        return signature(path)
    class Cancelled(Exception):pass
    class Logger:
        def __call__(self, line):pass
        def check_cancel(self):
            polls.append(1)
            if len(polls) == 5:
                if change == 'external':
                    (folder/'src/f.c').write_text('good external')
                if change == 'cancel':raise Cancelled()
                enough.set()
    enough = threading.Event()
    def wait():
        threading.current_thread().name = 'publication-waiter'
        return worker.sync('game', force=True, logger=Logger())
    monkeypatch.setattr(saves, '_render_partial', held)
    monkeypatch.setattr(worker, '_signature', traced)
    with ThreadPoolExecutor(2) as pool:
        publisher = pool.submit(worker.sync, 'game', force=True)
        assert prepared.wait(3)
        waiter = pool.submit(wait)
        try:
            if change == 'cancel':
                with pytest.raises(Cancelled):waiter.result(timeout=2)
            else:
                assert enough.wait(2)
                assert not waiter.done()
            assert len(scans) == 1, 'A waiting save repeatedly scanned every file'
            assert not (folder/'best/f.c').exists()
        finally:release.set()
        publisher.result(timeout=5)
        if change != 'cancel':waiter.result(timeout=5)
    assert not worker.rendering
    if change == 'external':
        assert net._function('f', 'game')['matched_source'] == 'good external'
        assert ('f', 'good external') in judged
        assert (folder/'src/f.c').read_text().strip() == 'good external'
    else:assert (folder/'best/f.c').read_text() == 'good pending\n'


def test_import_batches_function_identity_metadata(project, monkeypatch):
    net, folder, judged = project
    store = net.project_store('game')
    original = store.all
    def read(query, *args):
        assert not query.startswith('SELECT name,unit,vram,rom_offset FROM functions'), 'Unbatched function identities'
        return original(query, *args)
    monkeypatch.setattr(store, 'all', read)
    (folder/'src').mkdir(exist_ok=True)
    (folder/'src/f.c').write_text('good imported')
    assert net.progress.sync('game', force=True)
    assert judged == [('f', 'good imported')]
    assert net._function('f', 'game')['matched_source'] == 'good imported'
def test_signature_ignores_the_apps_temporary_save_files_and_files_that_vanish(project, monkeypatch):
    """A save writes `<file>.tmp` and renames it: a check that listed the folder meanwhile saw a different folder
    (or lost the whole directory when the temporary file vanished before its stat), and failed agents' calls."""
    net, folder, _ = project
    (folder / "best").mkdir(exist_ok=True)
    (folder / "best/f.c").write_text("int f;\n")
    before = Progress._signature(folder)
    stray = folder / "best/g.c.tmp"
    stray.write_text("half written")
    files = lambda signature: [item for item in signature if item[0].startswith('best/')]
    assert files(Progress._signature(folder)) == files(before)
    real = os.scandir
    def vanishing(path):
        entries = list(real(path))
        for entry in entries:
            if entry.name == "f.c":
                (folder / "best/f.c").unlink()
        return contextlib.nullcontext(iter(entries))
    monkeypatch.setattr(os, "scandir", vanishing)
    after = Progress._signature(folder)
    assert not any(item[1] is None for item in after if item[0] == "best") and files(after) == []


def test_deferring_publishes_database_only_changes_at_most_every_few_seconds(project, monkeypatch):
    """Eight agents rewrote the multi-megabyte manifest about once a second for attempts nobody had read yet."""
    net, folder, _ = project
    path = folder / saves.MANIFEST
    clock = [1000.0]
    monkeypatch.setattr(time, "monotonic", lambda: clock[0])
    def attempt(score):
        with net.store.tx() as db:
            db.execute("UPDATE functions SET best_source='int f;',best_score=? WHERE name='f'", (score,))
    attempt(50)
    with net.progress.deferring():
        assert net.progress.sync("game", force=True)
    first = path.read_text()
    for score in (40, 30):
        attempt(score)
        clock[0] += 1
        with net.progress.deferring():
            assert not net.progress.sync("game", force=True)
        assert path.read_text() == first  # (not rewritten yet)
    clock[0] += 10
    with net.progress.deferring():
        assert net.progress.sync("game", force=True)
    assert path.read_text() != first  # (after the wait, the latest attempts are published together)
    attempt(20)
    assert net.progress.sync("game", force=True)  # (an explicit sync, a save or shutdown never waits)


def test_tool_calls_do_not_wait_for_another_calls_publication(project):
    """Every engine lookup syncs, and a tool call waited at each one for whatever render another agent's call had in
    flight: with eight agents renaming, one rename_symbol took minutes. A tool call uses the current database; the
    renderer publishes it."""
    net, folder, _ = project
    net.progress.sync("game", force=True)
    with net.store.tx() as db:
        db.execute("UPDATE functions SET best_source='int f;' WHERE name='f'")
    net.progress.rendering["game"] = (folder, Progress._signature(folder))  # another call's render, still running
    answers = []
    def tool_call():
        with net.progress.deferring():
            answers.append(net.progress.sync("game", force=True))
    call = threading.Thread(target=tool_call, daemon=True)
    call.start()
    call.join(3)
    waited = call.is_alive()
    net.progress.rendering.pop("game", None)  # (lets a waiting call finish)
    call.join(5)
    assert not waited, "a tool call waited for another call's render"
    assert answers == [False]


def test_a_discarded_publication_still_counts_for_the_deferral(project, monkeypatch):
    """While agents kept changing the database each publication was discarded (its inputs changed while it
    rendered), so the deferral never started and every tool call rendered the whole project again."""
    net, folder, _ = project
    net.progress.sync("game", force=True)
    clock = [1000.0]
    monkeypatch.setattr(time, "monotonic", lambda: clock[0])
    tries = []
    monkeypatch.setattr(net.progress, "_publish_changes", lambda *args: tries.append(1) or False)
    for score in (50, 40, 30):
        with net.store.tx() as db:
            db.execute("UPDATE functions SET best_source='int f;',best_score=? WHERE name='f'", (score,))
        with net.progress.deferring():
            net.progress.sync("game", force=True)
        clock[0] += 1
    assert len(tries) == 1
    clock[0] += 10
    with net.progress.deferring():
        net.progress.sync("game", force=True)
    assert len(tries) == 2


def test_a_tool_call_reads_the_folder_once_per_project(project, monkeypatch):
    """Every engine lookup syncs: a rename made a dozen lookups, each checking every saved file under the project
    lock. Inside one tool call only the first runs; the next call, a retry and an explicit sync check again."""
    net, folder, _ = project
    runs = []
    checked = net.progress._sync_checked
    monkeypatch.setattr(net.progress, "_sync_checked", lambda *a, **k: runs.append(1) or checked(*a, **k))
    with net.progress.deferring():
        for _ in range(3):
            net.progress.sync("game")
        assert len(runs) == 1
        net.progress.sync("game", force=True)
        assert len(runs) == 2
    with net.progress.deferring():
        net.progress.sync("game")
    assert len(runs) == 3
    net.progress.sync("game")
    net.progress.sync("game")
    assert len(runs) >= 5  # (outside a tool call every sync runs, and its own lookup syncs again)


@pytest.mark.parametrize('tool,expected', [('compile_and_diff', 0), ('get_function', 1), ('resolve_addresses', 0)])
def test_a_judge_inside_a_tool_call_reads_the_folder_through_the_calls_own_checks(project, monkeypatch, tool, expected):
    """A compile read a 9,900-file save fully four times: the tool call before and after its work, and its judge
    before and after again, milliseconds apart. The judge now relies on the call's checks. A read-only tool reads
    the database as it is, with no check at all (get_function and get_context read the folder first:
    READS_SAVED_FILES); a compile's check before reads only what its judge reads
    (Progress.check_for_judging), and the project's autosave worker publishes what it wrote."""
    from decompnet.app import tools
    net, _, _ = project
    worker = net.progress
    agent, _ = net.local_agent('you')
    forced = []
    real = worker.sync

    def counted(slug, **kw):
        if kw.get('force'):
            forced.append(slug)
        return real(slug, **kw)
    monkeypatch.setattr(worker, 'sync', counted)

    def dispatch(*_):
        with worker.judging('game'):
            pass
        return 'judged'
    monkeypatch.setattr(tools, '_dispatch', dispatch)
    assert tools._invoke(net, agent, 'game', tool, {'function': 'f'}) == 'judged'
    assert len(forced) == expected
    forced.clear()
    with worker.judging('game'):  # outside a tool call (autopilot, the editor) the judge still checks both sides
        with net.store.tx() as db:
            db.execute("UPDATE functions SET best_source='int f(){return 2;}',best_score=5 WHERE name='f'")
    assert len(forced) == 1  # (the check after publishing it; the one before read only the manifest and headers)
    assert getattr(worker.local, 'checked_around', None) is None


def test_the_autosave_skips_a_project_whose_folder_was_deleted(project, monkeypatch):
    """#265: a project whose folder is gone has nothing to save into, only records to remove."""
    net, _, _ = project
    shutil.rmtree(net._project("game")["root"], ignore_errors=True)
    monkeypatch.setattr(net, "project_missing", lambda row: "Its folder is missing.")
    synced = []
    monkeypatch.setattr(net.progress, "sync", lambda slug, **kw: synced.append(slug))
    saves.Autosave(net).run_once()
    assert synced == []


def test_a_folder_check_that_fails_doesnt_stop_the_autosave(project, monkeypatch):
    """Review of #279: one failing folder check mustn't end the pass; the project counts as present."""
    net, _, _ = project
    shutil.rmtree(net._project("game")["root"], ignore_errors=True)
    monkeypatch.setattr(net, "project_missing", lambda row: (_ for _ in ()).throw(RuntimeError("database is locked")))
    synced = []
    monkeypatch.setattr(net.progress, "sync", lambda slug, **kw: synced.append(slug))
    saves.Autosave(net).run_once()
    assert synced == ["game"]


@pytest.mark.parametrize('failure', ['claim', 'toolchain'])
def test_a_failed_saved_check_cannot_acknowledge_and_delete_the_only_c(project, monkeypatch, failure):
    from decompnet import toolchains

    net, folder, judged = project
    with net.store.tx() as db:
        db.execute("UPDATE functions SET best_source='old candidate',best_score=10 WHERE name='f'")
    net.progress.sync('game', force=True)
    path = folder/'best/f.c'
    path.write_text('new candidate\n')
    original = net.attempt
    def fail(*args):
        if failure == 'toolchain':raise toolchains.ToolchainError('compiler unavailable')
        raise NetworkError('you hold another claim')
    monkeypatch.setattr(net, 'attempt', fail)
    with pytest.raises(NetworkError, match='Saved files are retained'):
        net.progress.sync('game', force=True)
    assert path.read_text() == 'new candidate\n'
    assert 'Could not verify saved C for f' in net.progress.errors['game']
    # A fresh app must still recover the input, rather than export the empty row
    # left when the import invalidated its previous candidate.
    monkeypatch.setattr(net, 'attempt', original)
    net.progress = Progress(net)
    net.progress.sync('game', force=True)
    assert net._function('f', 'game')['best_source'] == 'new candidate\n'
    assert net._function('f', 'game')['best_score'] == 10
    net.progress.sync('game', force=True)
    assert path.is_file()


def test_a_saved_folder_the_sync_refuses_does_not_fail_agents_tool_calls(project, monkeypatch, caplog):
    """An N64 game's folder lacked layout entries; every sync refused it, and since each tool call syncs before and
    after (and every lookup inside it), every helper's every tool failed and no work was possible. The tool now runs
    on the database; the folder's error stays where the app shows it, and nothing is written over the folder."""
    from decompnet.app import tools
    net, folder, _ = project
    (folder / "src").mkdir(exist_ok=True)
    (folder / "src/f.c").write_text("good code", encoding="utf-8")
    data = json.loads((folder / saves.MANIFEST).read_text())
    data["layout"][0]["name"] = "renamed"  # a layout edit that renamed f: still refused, it's the folder's to fix
    (folder / saves.MANIFEST).write_text(json.dumps(data), encoding="utf-8")
    before = (folder / saves.MANIFEST).read_bytes()
    agent, _ = net.local_agent("you")
    monkeypatch.setattr(tools, "_dispatch", lambda net, agent, slug, name, args: net._project(slug)["slug"] + " worked")
    with caplog.at_level("WARNING", logger="decompdecomp"):
        for _ in range(3):
            assert tools._invoke(net, agent, "game", "compile_and_diff", {"function": "f"}) == "game worked"
    assert "function layout" in net.progress.errors["game"]
    assert sum("tool calls continue with the database" in r.getMessage() for r in caplog.records) == 1
    assert (folder / saves.MANIFEST).read_bytes() == before
    with pytest.raises(NetworkError, match="function layout"):  # (outside a tool call the refusal still stands)
        net.progress.sync("game", force=True)


def test_a_pause_the_user_chose_still_holds_agents_tool_calls(project, monkeypatch):
    from decompnet.app import tools
    net, _, _ = project
    agent, _ = net.local_agent("you")
    monkeypatch.setattr(tools, "_dispatch", lambda *args: pytest.fail("ran while paused"))
    net.progress.pause("game")
    with pytest.raises(NetworkError, match="paused"):
        tools._invoke(net, agent, "game", "compile_and_diff", {"function": "f"})


def test_a_judge_that_changed_nothing_saved_skips_the_check_after_it(project, monkeypatch):
    """The forced check after a compile re-read every saved file's size and time (2.3 s of a 3.4 s compile on a
    real project) even when the compile changed nothing the files show. It runs only when something did."""
    net, folder, _ = project
    checks = []
    sync = net.progress.sync
    monkeypatch.setattr(net.progress, "sync",
                        lambda slug, **kw: (checks.append(True) if kw.get("force") else None) or sync(slug, **kw))
    with net.progress.judging("game"):
        pass  # (an attempt that wasn't better: no column the files are rendered from changed)
    assert checks == [], "nothing a judge reads changed, and nothing to publish"
    with net.progress.judging("game"):
        with net.store.tx() as db:
            db.execute("UPDATE functions SET status='matched',matched_source='int f(){}',best_source='int f(){}',"
                       "best_score=0 WHERE name='f'")
    assert checks == [True], "a match is published"
    assert any("int f(){}" in p.read_text() for p in folder.rglob("*.c"))
    assert not net.progress.unchanged("game", None)  # (no token read: never skipped)


def test_the_check_before_a_judge_reads_only_the_manifest_and_headers(project, monkeypatch):
    """A forced check stats every saved file; a judge reads only the manifest and the headers. With the last full
    check on record and those unchanged, the judge doesn't stat the rest (on macOS the folder's watch, which spares
    it, stops for the session once the machine is busy). Anything a judge reads changing runs the full check."""
    net, folder, _ = project
    worker = net.progress
    full = []
    real = worker.sync
    monkeypatch.setattr(worker, "sync", lambda slug, **kw: (full.append(1) if kw.get("force") else None) or real(slug, **kw))
    assert worker.check_for_judging("game") is False and full == []
    # Another function's file edited in place is not this judgment's input.
    some = next(folder.rglob("*.c"), None)
    if some is not None:
        some.write_text(some.read_text() + "\n")
        assert worker.check_for_judging("game") is False and full == []
    # The manifest or a header changed: the full check reads it before judging.
    manifest_path = folder / saves.MANIFEST
    later = manifest_path.stat().st_mtime + 5
    os.utime(manifest_path, (later, later))
    worker.check_for_judging("game")
    assert full
    full.clear()
    assert worker.check_for_judging("game") is False and full == []  # (acknowledged by that check)
    (folder / "include").mkdir(exist_ok=True)
    (folder / "include" / "extra.h").write_text("int x;\n")
    worker.check_for_judging("game")
    assert full
    full.clear()
    worker.signatures.pop("game", None)  # no full check on record
    from decompnet import request_timing
    with request_timing.capture() as timings:
        worker.check_for_judging("game")
    assert full
    # (the slow-call log says which reason made a compile wait for the whole check)
    assert timings.get("full_judge_check: no full check on record") == 1
    os.utime(manifest_path, (later + 5, later + 5))
    with request_timing.capture() as timings:
        worker.check_for_judging("game")
    assert timings.get("full_judge_check: the manifest or headers changed") == 1


def test_a_compile_tool_call_checks_only_what_its_judge_reads(project, monkeypatch):
    from decompnet.app import tools
    net, _, _ = project
    worker = net.progress
    agent, _ = net.local_agent("you")
    forced = []
    real = worker.sync
    monkeypatch.setattr(worker, "sync", lambda slug, **kw: (forced.append(1) if kw.get("force") else None) or real(slug, **kw))
    monkeypatch.setattr(tools, "_dispatch", lambda *_: "judged")
    assert tools._invoke(net, agent, "game", "compile_and_diff", {"function": "f"}) == "judged"
    assert forced == []
    tools._invoke(net, agent, "game", "share_knowledge", {"function": "f"})
    assert forced == [1], "other work tools still check the whole folder first"


def test_judge_tool_nested_lookups_reuse_verified_saved_inputs(project, monkeypatch):
    from decompnet.app import tools

    net, _, _ = project
    agent, _ = net.local_agent('worker')
    calls = []
    real = net.progress._sync_checked
    monkeypatch.setattr(net.progress, '_sync_checked',
                        lambda *a, **kw: calls.append(kw) or real(*a, **kw))

    def dispatch(*args):
        for _ in range(3):
            net.project_row('game')
        return 'judged'

    monkeypatch.setattr(tools, '_dispatch', dispatch)
    assert tools._invoke(net, agent, 'game', 'compile_variants', {}) == 'judged'
    assert calls == []


# A big game lost 415 of its 658 matches over three restarts: a header its project no longer used
# (include/common_main.h) made every sync recheck all saved C, quitting cut each pass off after under a minute,
# and the matches it hadn't reached stayed open with their C gone from the folder.

def test_a_leftover_header_nothing_includes_does_not_recheck_every_match():
    from decompnet.app.progress import affected_functions, included_headers
    old = {'headers': {'': 'common.h'}}
    rows = [{'name': 'a', 'unit': '', 'vram': 4, 'rom_offset': 4}]
    assert affected_functions(old, old, {'include/common_main.h'}, rows, set()) == set()
    assert affected_functions(old, old, {'include/common_main.h'}, rows, {'common_main.h'}) is None
    assert affected_functions(old, old, {'include/common_main.h'}, rows) is None  # (unknown: stay cautious)
    files = {'src/a.c': '#include "common.h"\n', 'include/common.h': '  # include <helpers/extra.h>\n',
             'README.md': '#include "readme.h"'}
    assert included_headers(files) == {'common.h', 'extra.h'}


def test_a_leftover_header_keeps_the_saved_matches(project):
    net, folder, judged = project
    (folder / "src").mkdir()
    (folder / "src/f.c").write_text("good", encoding="utf-8")
    net.progress.sync("game", force=True)
    assert net._function("f", "game")["status"] == "matched"
    before = len(judged)
    (folder / "include/common_main.h").write_text("/* a unit that went away */", encoding="utf-8")
    net.progress.sync("game", force=True)
    assert net._function("f", "game")["status"] == "matched" and len(judged) == before


def test_quitting_never_starts_a_saved_code_check(project):
    net, folder, judged = project
    (folder / "src").mkdir()
    (folder / "src/f.c").write_text("good", encoding="utf-8")
    net.progress.sync("game", force=True)
    before = len(judged)
    (folder / "include/common.h").write_text("broken header", encoding="utf-8")
    net.shutting_down = True
    assert net.progress.sync("game", force=True) is False
    fn = net._function("f", "game")
    assert fn["status"] == "matched" and fn["matched_source"] == "good" and len(judged) == before
    assert (folder / "src/f.c").read_text() == "good"
    net.shutting_down = False  # the next start judges the changed header
    net.progress.sync("game", force=True)
    assert net._function("f", "game")["status"] == "open" and len(judged) == before + 1


def test_interrupted_recheck_keeps_the_match_and_retries_after_restart(project, monkeypatch):
    net, folder, _ = project
    (folder / "src").mkdir()
    source = folder / "src/f.c"
    source.write_text("good", encoding="utf-8")
    net.progress.sync("game", force=True)
    header = folder / "include/common.h"
    header.write_text("changed header", encoding="utf-8")
    recheck = net._saved_match_verdict

    def unavailable(*_args, **_kwargs):
        raise NetworkError("the compiler was cancelled")

    monkeypatch.setattr(net, "_saved_match_verdict", unavailable)
    with pytest.raises(NetworkError, match="Saved files are retained"):
        net.progress.sync("game", force=True)
    store = net.project_store("game")
    fn = store.one("SELECT status,matched_source FROM functions WHERE name='f'")
    assert (fn["status"], fn["matched_source"]) == ("matched", "good")
    assert source.read_text() == "good"

    # Revert the folder to the last successful snapshot. The header already
    # changed in the DB, so a restart must still revisit the pending verdict.
    header.write_text("", encoding="utf-8")
    monkeypatch.setattr(net, "_saved_match_verdict", recheck)
    net.progress = Progress(net)
    net.progress.sync("game", force=True)
    assert net._function("f", "game")["status"] == "matched"
    assert not net.progress._pending_match_checks(store, net.project_row("game")["id"])


@pytest.mark.parametrize("outcome", ["exact", "mismatch", "timeout", "disk edit"])
def test_verified_function_stays_matched_and_unclaimable_until_saved_verdict(project, monkeypatch, outcome):
    from concurrent.futures import ThreadPoolExecutor

    from decompnet.compiler import CompileResult
    from decompnet.elfobj import FunctionObj
    from decompnet.network import Network

    net, folder, _ = project
    (folder / "src").mkdir()
    source = folder / "src/f.c"
    source.write_text("good original")
    net.progress.sync("game", force=True)
    source.write_text("saved edit")
    started, release = threading.Event(), threading.Event()
    target = FunctionObj("f", "mips", True, b"\x24\x02\x00\x01")
    candidate = FunctionObj("f", "mips", True, b"\x24\x02\x00\x02")

    def compile(*_args):
        started.set()
        assert release.wait(5)
        if outcome == "timeout":
            return CompileResult(False, None, "compiler timed out after 20s")
        return CompileResult(True, b"", "")

    monkeypatch.setattr(net, "_compile", compile)
    monkeypatch.setattr(net, "_saved_match_verdict", Network._saved_match_verdict.__get__(net))
    monkeypatch.setattr(net, "_evaluate", lambda *_: (target if outcome == "exact" else candidate, outcome == "exact", []))
    monkeypatch.setattr(net, "_target_obj", lambda *_: target)
    agent, _ = net.local_agent("other helper")
    store = net.project_store("game")
    with ThreadPoolExecutor(1) as pool:
        sync = pool.submit(net.progress.sync, "game", force=True)
        try:
            assert started.wait(5)
            with net.progress.view():
                assert net._function("f", "game")["matched_source"] == "good original"
                with pytest.raises(NetworkError, match="already matched"):
                    net.claim_row(agent, "game", "f")
                assert net.claim_row(agent, "game")["name"] == "g"
            if outcome == "disk edit":
                source.write_text("a later edit")
        finally:
            release.set()

        if outcome in ("disk edit", "timeout"):
            with pytest.raises(NetworkError, match="Saved files are retained"):
                sync.result(timeout=5)
        else:
            assert sync.result(timeout=5)

    fn = store.one("SELECT status,matched_source,best_source FROM functions WHERE name='f'")
    if outcome == "mismatch":
        assert (fn["status"], fn["matched_source"], fn["best_source"]) == ("open", None, "saved edit")
        assert (folder / "best/f.c").read_text() == "saved edit\n"
    elif outcome == "exact":
        assert (fn["status"], fn["matched_source"]) == ("matched", "saved edit")
    else:
        assert (fn["status"], fn["matched_source"]) == ("matched", "good original")


def test_a_sync_resumes_an_interrupted_check_in_the_background_but_not_while_quitting(project):
    net, _, _ = project
    pid = net._project("game")["id"]
    tasks = []
    net.startup = SimpleNamespace(add=lambda label, work, **kw: tasks.append((label, kw)), start=lambda: None)
    net.progress._resume_reverify("game")
    assert tasks == []  # nothing reopened: nothing to do
    with net.project_store("game").tx() as db:
        db.execute("INSERT INTO settings VALUES(?,?)", (f"saved_reverify:{pid}", '["f"]'))
    net.shutting_down = True
    net.progress._resume_reverify("game")
    assert tasks == []
    net.shutting_down = False
    net.progress._resume_reverify("game")
    net.progress._resume_reverify("game")  # (once at a time)
    assert len(tasks) == 1 and tasks[0][1] == {"project": "game", "with_log": True}


def test_an_automatic_resume_only_uses_c_judged_with_todays_header(project):
    from decompnet.app import match_reconciliation
    net, _, _ = project
    pid = net._project("game")["id"]
    with net.store.tx() as db:
        db.execute("INSERT INTO context_versions(project_id,version,header,created_at,unit) VALUES(?,2,'today',1,'')",
                   (pid,))
        fid = db.execute("SELECT id FROM functions WHERE name='f'").fetchone()["id"]
        db.execute("INSERT INTO attempts(function_id,agent_id,score,compiled,context_version,source,created_at) "
                   "VALUES(?,NULL,0,1,1,'void f(void) {}',0)", (fid,))
        db.execute("UPDATE functions SET best_source='void f(void) { }' WHERE id=?", (fid,))
    proj = net.project_row("game")
    fn = net.store.one("SELECT * FROM functions WHERE id=?", fid)
    every = match_reconciliation.candidates(net, proj, fn, {})
    assert any(header == "" for _, header, _ in every)  # (the manual recovery may bring an old header back)
    current = match_reconciliation.candidates(net, proj, fn, {}, current_header=True)
    assert current and all(header == "today" for _, header, _ in current)
    assert [origin for *_, origin in current] == [
        "match kept as best attempt", "distinct exact attempt, current header",
    ]


def test_a_read_only_tool_never_waits_for_a_recheck(project, monkeypatch):
    """read_data waited 601 s and resolve_addresses 188 s behind a full recheck of the folder, for nothing they read."""
    from concurrent.futures import ThreadPoolExecutor

    from decompnet.app import tools
    from decompnet.app.progress import _Recheck
    net, folder, _ = project
    agent, _ = net.local_agent("you")
    net.progress.rechecking["game"] = _Recheck(folder, net.progress._signature(folder), ready=False)
    monkeypatch.setattr(tools, "_dispatch", lambda *a: "read")
    try:
        with ThreadPoolExecutor(1) as pool:
            for tool in ("resolve_addresses", "read_data", "guess_struct", "last_diff"):
                assert pool.submit(tools._invoke, net, agent, "game", tool, {"function": "f"}).result(timeout=5) == "read"
    finally:
        net.progress.rechecking.pop("game", None)


def test_a_compile_leaves_publishing_to_the_autosave_and_a_header_edit_publishes_at_once(project, monkeypatch):
    """Eight helpers each publishing their own call's change held the project's lock a third of a compile's time."""
    from decompnet.app import tools
    net, folder, _ = project
    agent, _ = net.local_agent("you")
    forced = []
    real = net.progress.sync
    monkeypatch.setattr(net.progress, "sync", lambda slug, **kw: (forced.append(1) if kw.get("force") else None) or real(slug, **kw))

    def matching(*_):
        with net.store.tx() as db:
            db.execute("UPDATE functions SET best_source='int f(){return 3;}',best_score=4 WHERE name='f'")
        return "better"
    monkeypatch.setattr(tools, "_dispatch", matching)
    assert tools._invoke(net, agent, "game", "compile_and_diff", {"function": "f"}) == "better"
    assert forced == [], "the autosave worker publishes it"
    assert not any("return 3" in p.read_text() for p in folder.rglob("*.c"))
    net.progress.sync("game", force=True)  # (what the worker does)
    assert any("return 3" in p.read_text() for p in folder.rglob("*.c"))
    forced.clear()

    def edited(*_):
        with net.store.tx() as db:
            db.execute("UPDATE functions SET best_source='int f(){return 5;}',best_score=3 WHERE name='f'")
        return "edited"
    monkeypatch.setattr(tools, "_dispatch", edited)
    tools._invoke(net, agent, "game", "edit_context", {})
    assert len(forced) >= 2, "checked before and published after (at most every DEFER_SECONDS inside a call)"


def test_the_check_before_a_judge_ignores_other_functions_new_files(project):
    net, folder, _ = project
    worker = net.progress
    (folder / "src").mkdir(exist_ok=True)
    worker.sync("game", force=True)  # (the folder as acknowledged)
    (folder / "src" / "another.c").write_text("int another(){return 0;}\n")
    calls = []
    real = worker.sync
    worker.sync = lambda slug, **kw: calls.append(kw) or real(slug, **kw)
    try:
        assert worker.check_for_judging("game") is False and calls == []
        assert worker.judge_checks.get("narrow", 0) >= 1
    finally:
        del worker.sync


def test_a_saved_layout_joins_over_alignment_filler_the_new_analysis_left_out():
    # An older analysis kept a non-zero alignment word inside a function; automatic_boundaries now leaves it out.
    jr, nop, entry = 0x03E00008, 0, 0x27BDFFE8
    head = split.RomFunction("f", 0x1000, 0, "", [split.AsmLine(0, 0x1000, entry, "addiu", "$sp, $sp, -0x18"),
                                                   split.AsmLine(4, 0x1004, jr, "jr", "$ra"),
                                                   split.AsmLine(8, 0x1008, nop, "nop", "")], Path("unused.s"))
    tail = split.RomFunction("g", 0x1010, 0x10, "", [split.AsmLine(0x10, 0x1010, entry, "addiu", "$sp, $sp, -0x18")],
                             Path("unused.s"))
    image = {0x1004: jr.to_bytes(4, "big"), 0x100C: b"\x12\x34\x56\x78"}
    joined = split.join_saved_functions([head, tail], 0x1000, 0x1014, lambda address, n: image[address])
    assert [line.word for line in joined.lines] == [entry, jr, nop, 0x12345678, entry]
    with pytest.raises(ValueError):  # a non-zero word anywhere else is still a real gap
        split.join_saved_functions([head, tail], 0x1000, 0x1018, lambda address, n: b"\0\0\0\1")


@pytest.mark.parametrize("manifest_changed", [False, True])
def test_editor_attempt_checks_inputs_once_and_leaves_publication_to_autosave(project, monkeypatch, manifest_changed):
    from decompnet.app.engine.judging import JudgeMixin
    from decompnet.attempt_status import watch

    net, folder, _ = project
    agent, _ = net.local_agent("you")
    source = "int f(void) { return 4; }"
    if manifest_changed:
        path = folder / saves.MANIFEST
        stamp = path.stat().st_mtime_ns
        os.utime(path, ns=(stamp, stamp + 1_000_000_000))

    syncs, stages = [], []
    real_sync = net.progress.sync

    def sync(slug, **kwargs):
        syncs.append(kwargs.get("force", False))
        return real_sync(slug, **kwargs)

    def record_attempt(agent, function, source, project):
        fn = net._function(function, project)
        version = net._context(fn["project_id"])["version"]
        net._record(fn, agent, 0, source, version, matched=True)
        return {"matched": True}

    monkeypatch.setattr(net.progress, "sync", sync)
    monkeypatch.setattr(net, "_attempt", record_attempt)
    with watch("f", lambda progress: stages.append(progress["stage"])):
        assert JudgeMixin.attempt(net, agent, "f", source, "game", publish=False)["matched"]

    assert syncs == ([True] if manifest_changed else [])
    assert stages == ["starting", *(["waiting"] if manifest_changed else []), "compiling", "saving"]
    with net.progress.view():
        assert net._function("f", "game")["matched_source"] == source
    assert not (folder / "src" / "f.c").exists()

    saves.Autosave(net).run_once(force=False)
    assert source in (folder / "src" / "f.c").read_text()


@pytest.mark.parametrize('edited', [False, True])
def test_waiter_coalesces_only_an_acknowledged_unchanged_recheck(project, monkeypatch, edited):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Condition, Event

    from decompnet.app.progress import _config_key, _Recheck

    net, folder, _ = project
    worker = net.progress
    row = net.project_row('game', sync=False)
    signature = worker._signature(folder)
    active = _Recheck(folder, signature)
    worker.rechecking['game'] = active
    entered = Event()
    real_wait = Condition.wait

    def on_wait(condition, timeout=None):
        if condition._lock is worker._project_lock('game'):
            entered.set()
        return real_wait(condition, timeout=timeout)

    monkeypatch.setattr(Condition, 'wait', on_wait)
    decisions = []
    checked = worker._joined_recheck

    def joined(*args):
        value = checked(*args)
        decisions.append(value)
        return value

    monkeypatch.setattr(worker, '_joined_recheck', joined)
    with ThreadPoolExecutor(1) as pool:
        future = pool.submit(worker.sync, 'game', force=True)
        try:
            assert entered.wait(3)
        finally:
            with worker._project_lock('game'):
                active.acknowledged = signature, _config_key(row, net.cfg(row))
                if edited:
                    manifest = folder / saves.MANIFEST
                    manifest.write_text(manifest.read_text() + '\n')
                worker.rechecking.pop('game', None)
        future.result(timeout=5)
    assert decisions == [not edited]


def test_global_types_come_back_through_save_and_restore(project, tmp_path, monkeypatch):
    """A type given to data (Globals tab) is saved by address, even for a global still called D_xxxxxxxx."""
    net, folder, _ = project
    pid = net._project("game")["id"]
    with net.store.tx() as db:
        db.execute("INSERT INTO symbols(project_id,name,address,size,kind,c_type,type_source) VALUES(?,?,?,?,?,?,?)",
                   (pid, "D_800A4DFC", 0x800A4DFC, 4, "data", "f32", "emulator"))
    saves.save(net, "game")
    saved = json.loads((folder / saves.MANIFEST).read_text())
    assert saved["global_types"] == [{"address": 0x800A4DFC, "type": "f32", "source": "emulator"}]

    work = tmp_path / "fresh"
    work.mkdir()
    fresh = RomNetwork(work / "app.db", work)
    console = SimpleNamespace(read_game=lambda *args: SimpleNamespace(info={"sha1": "demo"}))
    monkeypatch.setattr(saves.consoles, "identify", lambda _: console)

    def import_game(*_args, **_kwargs):
        config = {"kind": "rom", "platform": "n64", "rom": {"sha1": "demo"}}
        with fresh.store.tx() as db:
            new = db.execute("INSERT INTO projects(slug,name,root,config) VALUES('game','Game',?,?)",
                             (str(work / "game"), json.dumps(config))).lastrowid
            db.execute("INSERT INTO context_versions(project_id,version,header,created_at,unit) VALUES(?,1,'',0,'')", (new,))
            for name, address in (("f", 4096), ("g", 4100)):
                db.execute("INSERT INTO functions(project_id,name,vram,size,n_insns,status,unit) "
                           "VALUES(?,?,?,4,1,'open','')", (new, name, address))
            db.execute("INSERT INTO symbols(project_id,name,address,size,kind) VALUES(?,?,?,?,?)",
                       (new, "D_800A4DFC", 0x800A4DFC, 4, "data"))
        return "game"

    monkeypatch.setattr(fresh, "import_rom", import_game)
    monkeypatch.setattr(fresh, "apply_remote_layout", lambda *args: None)
    out = saves.restore(fresh, str(folder), Path("unused-own-game.bin"), log=lambda *_: None)
    row = fresh.project_store(out["slug"]).one("SELECT c_type, type_source FROM symbols WHERE address=?", 0x800A4DFC)
    assert (row["c_type"], row["type_source"]) == ("f32", "emulator")


def test_merging_global_types_by_address():
    from copy import deepcopy

    from decompnet.app.progress import _merge_manifest
    old = {"global_types": [{"address": 4, "type": "s32", "source": "agent"}]}
    new = deepcopy(old); new["global_types"][0]["type"] = "f32"
    current = deepcopy(old); current["global_types"].append({"address": 8, "type": "u8", "source": "emulator"})
    merged = _merge_manifest(old, new, current)
    assert {i["address"]: i["type"] for i in merged["global_types"]} == {4: "f32", 8: "u8"}


def _interrupt_the_saved_judge(net, monkeypatch):
    """Make the next saved judge stop partway, as a helper's match landing meanwhile, Stop or a restart does."""
    def stopped(*args, **kwargs):
        raise NetworkError("Saved-progress compilation stopped.")
    monkeypatch.setattr(net.progress, "_judge_saved", stopped)


def test_files_a_sync_wrote_are_recorded_even_when_its_judge_stops(project, monkeypatch):
    """An import wrote the database's C, then its judge stopped: the baseline recorded nothing, so every later
    sync took the app's own writes for contributions and judged the whole folder again (an N64 game's checkpoint
    said "1572 more file(s) changed while capturing progress" for days)."""
    net, folder, judged = project
    pid = net._project("game")["id"]
    with net.store.tx() as db:
        db.execute("UPDATE functions SET status='matched',matched_source='good f',matched_at=1 WHERE name='f'")
    net.progress.sync("game", force=True)
    # A contribution (g's draft) and the database's newer f arrive together.
    (folder / "best").mkdir(exist_ok=True)
    (folder / "best/g.c").write_text("contributed g", encoding="utf-8")
    with net.store.tx() as db:
        db.execute("UPDATE functions SET matched_source='good f renamed' WHERE name='f'")
    original = net.progress._judge_saved
    _interrupt_the_saved_judge(net, monkeypatch)
    with pytest.raises(NetworkError):
        net.progress.sync("game", force=True)
    assert (folder / "src/f.c").read_text() == "good f renamed\n"
    baseline = net.progress._baseline(pid)
    from decompnet.app.progress import _hash
    assert baseline.disk.files["src/f.c"] == _hash("good f renamed\n")
    assert "best/g.c" not in baseline.disk.files  # the contribution is still judged next time
    # A fresh Progress reads the record from the database, not memory.
    net.progress.baselines.pop(pid, None)
    monkeypatch.setattr(net.progress, "_judge_saved", original)
    judged.clear()
    net.progress.sync("game", force=True)
    assert ("g", "contributed g") in judged and not any(name == "f" for name, _ in judged)
    assert net._function("f", "game")["status"] == "matched"
    assert not net.progress.sync("game", force=True)


def test_check_again_keeps_a_match_whose_saved_copy_the_app_wrote_before_a_rename(project, monkeypatch):
    """Check again judged the app's own older copies (written before rename_symbol rewrote the matches, by a save
    whose judge stopped) like a person's edit, and reopened four matches of an N64 game from them."""
    net, folder, judged = project
    pid = net._project("game")["id"]
    with net.store.tx() as db:
        db.execute("UPDATE functions SET status='matched',matched_source='good f',matched_at=1 WHERE name='f'")
    net.progress.sync("game", force=True)
    (folder / "best").mkdir(exist_ok=True)
    (folder / "best/g.c").write_text("contributed g", encoding="utf-8")
    with net.store.tx() as db:
        db.execute("UPDATE functions SET matched_source='good f v2' WHERE name='f'")
    original = net.progress._judge_saved
    _interrupt_the_saved_judge(net, monkeypatch)
    with pytest.raises(NetworkError):
        net.progress.sync("game", force=True)
    monkeypatch.setattr(net.progress, "_judge_saved", original)
    # The rename: the database moves on again; its folder copy is the app's own, now stale.
    with net.store.tx() as db:
        db.execute("UPDATE functions SET matched_source='good f renamed' WHERE name='f'")
        fid = db.execute("SELECT id FROM functions WHERE name='f'").fetchone()["id"]
        db.execute("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                   (f"saved_match_checks:{pid}", json.dumps({str(fid): ""})))
    net.progress.sync("game", force=True)
    fn = net._function("f", "game")
    assert fn["status"] == "matched" and fn["matched_source"] == "good f renamed"
    assert (folder / "src/f.c").read_text() == "good f renamed\n"


def test_stale_auto_generated_layout_name_self_heals_on_sync(project):
    net, folder, _ = project
    with net.store.tx() as db:
        db.execute("UPDATE functions SET name='piCopyBytes' WHERE name='f'")
    (folder / "src").mkdir(exist_ok=True)
    (folder / "src/piCopyBytes.c").write_text("good code", encoding="utf-8")
    data = json.loads((folder / saves.MANIFEST).read_text())
    data["layout"][0]["name"] = "func_80027F00"
    (folder / saves.MANIFEST).write_text(json.dumps(data), encoding="utf-8")

    net.progress.sync("game", force=True)
    healed = json.loads((folder / saves.MANIFEST).read_text())
    assert healed["layout"][0]["name"] == "piCopyBytes"


def test_restore_links_does_not_crash_on_progress_network_error(project, caplog):
    net, folder, _ = project
    (folder / "src").mkdir(exist_ok=True)
    (folder / "src/f.c").write_text("good code", encoding="utf-8")
    data = json.loads((folder / saves.MANIFEST).read_text())
    data["layout"][0]["name"] = "renamed"
    (folder / saves.MANIFEST).write_text(json.dumps(data), encoding="utf-8")
    with net.project_store("game").tx() as db:
        db.execute(
            "UPDATE projects SET config=json_set(config,'$.link',json(?)) WHERE slug='game'",
            (json.dumps({"url": "http://example.invalid", "room": "r", "token": "t", "member": "m"}),),
        )

    net.progress = Progress(net)
    with caplog.at_level("WARNING"):
        net.restore_links()
    assert any("Could not restore room link for game" in r.getMessage() for r in caplog.records)




def renamed_match(project, *, committed=False, source="/* calls g */ int old_f(void) { return old_g(); } /* good */"):
    """A match saved as src/old_f.c when f was called old_f, and g old_g."""
    net, folder, judged = project
    layout = [{"name": "old_f", "vram": 4096, "size": 4, "status": "open"},
              {"name": "old_g", "vram": 4100, "size": 4, "status": "open"}]
    (folder / "src").mkdir(exist_ok=True)
    (folder / "src/old_f.c").write_text(source, encoding="utf-8")
    if committed:
        current = (folder / saves.MANIFEST).read_text()
        manifest(folder, layout=layout)
        for args in (("init", "-q"), ("add", "decompdecomp.json"),
                     ("-c", "user.name=Test", "-c", "user.email=test@example.invalid", "commit", "-qm", "before")):
            subprocess.run(["git", "-C", str(folder), *args], check=True)
        (folder / saves.MANIFEST).write_text(current, encoding="utf-8")
    judged.clear()
    return net, folder, judged


def test_a_renamed_functions_match_is_checked_under_its_new_name(project):
    """Renames moved matches to unlisted/, which Git ignores: they looked deleted, and a merge would have kept that."""
    net, folder, judged = renamed_match(project, committed=True)
    net.progress.sync("game", force=True)
    expected = "/* calls g */ int f(void) { return g(); } /* good */"
    assert [(name, source.strip()) for name, source in judged] == [("f", expected)]
    assert net._function("f", "game")["status"] == "matched"
    assert (folder / "src/f.c").read_text().strip() == expected
    assert "old_f" in (folder / "unlisted/src/old_f.c").read_text()  # (as it was saved)
    assert not (folder / "src/old_f.c").exists()


def test_a_renamed_functions_match_that_fails_its_check_keeps_the_original(project):
    net, folder, _ = renamed_match(project, committed=True, source="int old_f(void) { return 0; }")
    net.progress.sync("game", force=True)
    assert net._function("f", "game")["status"] == "open"
    assert (folder / "unlisted/src/old_f.c").read_text() == "int old_f(void) { return 0; }"


def test_a_match_is_not_moved_to_another_function_when_its_address_is_unknown(project):
    net, folder, judged = renamed_match(project)  # (no commit that has the old names)
    net.progress.sync("game", force=True)
    assert judged == [] and not (folder / "src/f.c").exists()
    assert (folder / "unlisted/src/old_f.c").is_file()


@pytest.mark.parametrize("change", ["matched", "shared address", "set aside"])
def test_a_renamed_functions_match_never_replaces_or_guesses(project, change):
    net, folder, _ = renamed_match(project, committed=True)
    pid = net.store.one("SELECT id FROM projects WHERE slug='game'")["id"]
    disk = _read(folder)
    with net.store.tx() as db:
        if change == "shared address":
            db.execute("INSERT INTO functions(project_id,name,vram,size,n_insns,status,unit) "
                       "VALUES(?,'overlay',4096,4,1,'open','')", (pid,))
        else:
            db.execute("UPDATE functions SET status=? WHERE name='f'", ("matched" if change == "matched" else "asm",))
    repaired = _repair(net, pid, folder, disk, lambda *_: None)
    assert "src/f.c" not in repaired and not (folder / "src/f.c").exists()
    assert (folder / "unlisted/src/old_f.c").is_file()


def test_unlisted_files_are_never_replaced_by_other_c(project):
    net, folder, _ = renamed_match(project)
    (folder / "unlisted/src").mkdir(parents=True)
    (folder / "unlisted/src/old_f.c").write_text("an earlier match")
    net.progress.sync("game", force=True)
    assert (folder / "unlisted/src/old_f.c").read_text() == "an earlier match"
    assert "old_g" in (folder / "unlisted/src/old_f.2.c").read_text()


def test_the_pause_also_holds_open_functions_saved_c_until_check_again(project):
    # A game's nine open functions' saved C was re-judged every few minutes while the pause was on.
    net, folder, judged = project
    _identical_saved_match(net, folder)
    net.progress.sync("game", force=True)
    judged.clear()
    net.progress.matched_rechecks_paused = True
    (folder / "best").mkdir(exist_ok=True)
    (folder / "best/g.c").write_text("contributed draft\n", encoding="utf-8")
    net.progress.sync("game")
    assert judged == []
    net.progress.sync("game", force=True)  # Check again still judges it
    assert judged == [("g", "contributed draft\n")]


def test_gcc_295_dotted_symbol_names_are_accepted():
    """agbcp names secondary vtables and plain destructors with dots; a progress folder lists them as symbols."""
    from decompnet.app.progress import _valid_symbol_name
    assert _valid_symbol_name({"name": "__vt_11ScriptScene.15HardwareContext", "kind": "data"})
    assert _valid_symbol_name({"name": "_._14TilePoolRef756", "kind": "func"})
    assert not _valid_symbol_name({"name": "_._15TilePoolRef756", "kind": "func"})  # the length must be the name's
    assert not _valid_symbol_name({"name": "__vt_11ScriptScene.15HardwareContext", "kind": "func"})


def test_a_saved_best_is_the_databases_c_although_the_save_added_a_newline():
    """A save writes C with a final newline the database's copy may not have: compared raw, every read of the folder
    judged ~140 saved attempts again."""
    from decompnet.app.saves import _same_saved
    assert _same_saved("int f(void) { return 0; }", "int f(void) { return 0; }\n")
    assert _same_saved("int f(void) { return 0; }\n", "int f(void) { return 0; }\n")
    assert not _same_saved("int f(void) { return 1; }", "int f(void) { return 0; }\n")
    assert not _same_saved(None, "x\n")


def test_the_pause_also_holds_a_full_recheck_of_unchanged_saved_functions(project):
    """An N64 game's agents renamed symbols while "Pause automatic rechecks" was on: each rename changed a shared
    input, and every tool call's sync judged all 1,100 saved functions again ("Rechecking saved progress" for
    minutes, every few minutes). Saved C the database already gave its verdict on waits for the pause to lift."""
    net, folder, judged = project
    pid = _identical_saved_match(net, folder)
    with net.store.tx() as db:
        db.execute("UPDATE functions SET best_source='draft g',best_score=10 WHERE name='g'")
    net.progress.sync("game", force=True)
    judged.clear()
    with net.store.tx() as db:
        db.execute("INSERT INTO claims(function_id,agent_id,claimed_at,expires_at) "
                   "SELECT id,1,0,9e9 FROM functions WHERE name='g'")
    net.progress.matched_rechecks_paused = True
    (folder / "include/common.h").write_text("int shared_input;\n", encoding="utf-8")
    net.progress.sync("game", force=True)
    assert judged == []
    assert net._function("f", "game")["status"] == "matched"
    assert saves._same_saved(net._function("g", "game")["best_source"], "draft g\n")
    assert net.project_store(pid).one("SELECT 1 FROM claims WHERE function_id=(SELECT id FROM functions WHERE name='g')")
    # A changed file is still judged at once.
    (folder / "best/g.c").write_text("contributed draft\n", encoding="utf-8")
    net.progress.sync("game", force=True)
    assert judged == [("g", "contributed draft\n")]

    # Resuming verification (the banner's Resume, Check again) judges what waited, without waiting for the interval.
    judged.clear()
    net.progress.matched_rechecks_paused = False
    with net.progress.explicit():
        net.progress.sync("game", force=True)
    assert ("f", "good local\n") in judged
    assert not net.progress._pending_match_checks(net.store, pid)


def test_a_match_saved_with_a_function_only_profile_doesnt_send_other_compiles_to_the_full_check(project, monkeypatch):
    """A match saved with a compiler profile for one function is published at once (a compiler setting isn't
    deferred like a plain match). From the write until the end of that sync the manifest differed from the
    acknowledged one, so each compile of the project took the full check, queued behind the project lock the
    publishing sync held (minutes, in a busy app). What this app wrote is vouched for as it is written."""
    from decompnet.app import source_preparation as prep
    net, folder, _ = project
    worker = net.progress
    agent, _ = net.local_agent("autopilot")
    net._update_cfg("game", lambda cfg: cfg.update(compiler={"toolchain": "ido-5.3", "flags": ["-O2"]}))
    with net.store.tx() as db:
        db.execute("UPDATE functions SET best_source='int f(){x}',best_score=10 WHERE name='f'")
    worker.sync("game", force=True)
    fn = net._function("f", "game")
    with net.store.tx() as db:
        db.execute("INSERT INTO claims VALUES(?,?,?,?)", (fn["id"], agent.id, 0, 9e12))
    expected = prep.inputs(net, net.project_row("game"), fn)
    full, seen = [], []
    real_sync, real_remember = worker.sync, worker._remember_changes
    monkeypatch.setattr(worker, "sync", lambda slug, **kw: (full.append(1) if kw.get("force") else None) or real_sync(slug, **kw))

    def remember(*args, **kw):
        # (the publish has written the manifest; the sync hasn't acknowledged it yet: another helper's compile now)
        assert "function_compilers" in (folder / saves.MANIFEST).read_text()
        full.clear()
        seen.append(worker.check_for_judging("game", function="g"))
        seen.append(list(full))
        return real_remember(*args, **kw)
    monkeypatch.setattr(worker, "_remember_changes", remember)
    with worker.judging("game"):
        net._record(fn, agent, 0, "int f(){}", 0, matched=True,
                    effective_settings={"compiler": {"toolchain": "ido-5.3", "flags": ["-O3"]}},
                    prepared_header="int x;", prepared_inputs=expected,
                    prepared_compiler={"toolchain": "ido-5.3", "flags": ["-O3"]})
    assert seen and seen[0] is False and seen[1] == [], worker.judge_checks


def test_an_edit_made_meanwhile_is_not_vouched_for_with_the_publish(project):
    """The vouching covers the files this app wrote, and only while the others are what the last full check saw."""
    net, folder, _ = project
    worker = net.progress
    text = saves.read_saved(folder, saves.MANIFEST)
    worker._acknowledge_judge_inputs("game", folder, {saves.MANIFEST: text})
    assert worker.judge_acks.get("game")  # (the manifest as it stands is what was written)
    worker.judge_acks.clear()
    worker._acknowledge_judge_inputs("game", folder, {saves.MANIFEST: text.replace("{", '{\n "other": 1,', 1)})  # (not what the file holds)
    assert not worker.judge_acks
    (folder / "include").mkdir(exist_ok=True)
    (folder / "include" / "other.h").write_text("int y;\n")  # (an edit nobody here wrote)
    worker._acknowledge_judge_inputs("game", folder, {saves.MANIFEST: text})
    assert not worker.judge_acks



def test_a_tool_call_defers_a_one_function_compiler_profile_with_its_match(project, monkeypatch):
    """A match saved with its own compiler profile changes function_compilers, and publishing that at once rewrote a
    5,600 function game's 22 MB manifest on every save: 2 s each, under the project lock. It waits like the match;
    any other compiler setting is still published at once."""
    net, folder, _ = project
    path = folder / saves.MANIFEST
    clock = [1000.0]
    monkeypatch.setattr(time, "monotonic", lambda: clock[0])
    with net.progress.deferring():
        net.progress.sync("game", force=True)
    with net.store.tx() as db:
        db.execute("UPDATE functions SET best_source='int f;',best_score=5 WHERE name='f'")
    with net.progress.deferring():
        net.progress.sync("game", force=True)  # (starts the DEFER_SECONDS wait)
    profile = {"function": "f", "vram": 0x80000400, "toolchain": "ido-5.3", "flags": ["-O1"]}
    net._update_cfg("game", lambda cfg: cfg.__setitem__("function_compilers", {"1:2147484672": profile}),
                    synchronize=False)
    before = path.read_text()
    clock[0] += 1
    with net.progress.deferring():
        assert not net.progress.sync("game", force=True)
    assert path.read_text() == before
    clock[0] += 10
    with net.progress.deferring():
        assert net.progress.sync("game", force=True)
    assert saves.read_manifest(folder)["function_compilers"] == {"1:2147484672": profile}
    net._update_cfg("game", lambda cfg: cfg.__setitem__("instructions", "keep names"), synchronize=False)
    clock[0] += 1
    with net.progress.deferring():
        assert net.progress.sync("game", force=True)
    assert saves.read_manifest(folder)["instructions"] == "keep names"
