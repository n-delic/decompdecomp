"""#7531: a profile bundle approved while a saved-progress import is in flight keeps its profile and private header.

An import renders the database, waits (its verification lane, the writer) and then applies its merge. On a busy N64
game, 13 matches lost the function profile and private header their bundle had just published: the import put back
the settings and headers of its older render, and a later recheck would have reopened the matches.
"""

import json
import threading

from decompnet.app import progress as progress_module
from decompnet.app import saves
from decompnet.project import compiler_for

from .test_progress import (
    manifest,
    project,  # noqa: F401,F811  (the fixture)
)

KEY = "1:4096"
PROFILE = {"vram": 4096, "function": "f", "toolchain": "gcc-2.7.2-kmc", "flags": ["-O1"]}


def _approve_bundle(net, pid, *, header=True):
    """What prepared_evidence.publish_profile and promote_context write for f, from another thread."""
    def run():
        with net.store.tx() as db:
            cfg = json.loads(db.execute("SELECT config FROM projects WHERE id=?", (pid,)).fetchone()[0])
            cfg.setdefault("function_compilers", {})[KEY] = PROFILE
            db.execute("UPDATE projects SET config=? WHERE id=?", (json.dumps(cfg), pid))
            if header:
                version = db.execute("SELECT MAX(version) FROM context_versions").fetchone()[0] + 1
                db.execute("INSERT INTO context_versions(project_id,version,header,created_at,unit) "
                           "VALUES(?,?,'int own;',0,'local_source_1')", (pid, version))
                db.execute("UPDATE functions SET unit='local_source_1' WHERE name='f'")
            db.execute("UPDATE functions SET status='matched',matched_source='good f',best_source='good f',"
                       "best_score=0,matched_at=1e12 WHERE name='f'")
    thread = threading.Thread(target=run)
    thread.start()
    thread.join(30)


def _kept(net, pid):
    cfg = json.loads(net.store.one("SELECT config FROM projects WHERE id=?", pid)["config"])
    return cfg.get("function_compilers", {}).get(KEY)


def _header(net):
    return net.store.one("SELECT 1 FROM context_versions WHERE unit='local_source_1'") is not None


def _contribute(folder, text):
    (folder / "best").mkdir(exist_ok=True)
    (folder / "best/g.c").write_text(text, encoding="utf-8")


def test_a_bundle_approved_after_the_import_was_planned_keeps_its_profile_and_header(project, monkeypatch):  # noqa: F811
    """The plan passed its last check, then the bundle committed before the import's own transaction."""
    net, folder, _ = project
    pid = net._project("game")["id"]
    _contribute(folder, "draft 1\n")
    real = progress_module.Progress._sync
    approved = []

    def sync(self, slug, logger=None, *, admit=None):
        def admitted(current):
            admit(current)
            if not approved:
                approved.append(True)
                _approve_bundle(net, pid)
        return real(self, slug, logger, admit=admitted if admit is not None else None)
    monkeypatch.setattr(progress_module.Progress, "_sync", sync)
    net.progress.sync("game", force=True)
    assert approved
    assert _kept(net, pid) == PROFILE
    assert _header(net)
    # and the folder says so, so the next contribution's import doesn't read it as a deletion
    monkeypatch.setattr(progress_module.Progress, "_sync", real)
    _contribute(folder, "draft 2\n")
    net.progress.sync("game", force=True)
    assert _kept(net, pid) == PROFILE and _header(net)
    assert KEY in json.loads((folder / saves.MANIFEST).read_text())["function_compilers"]


def test_a_bundle_approved_while_the_saved_judge_runs_is_published_with_the_folder(project, monkeypatch):  # noqa: F811
    """The import's final render saw the bundle; recorded as published but never written, the next import took the
    folder's older manifest for the user deleting the profile."""
    net, folder, judged = project
    pid = net._project("game")["id"]
    real_attempt = net.attempt

    def attempt(agent, name, source, slug):
        result = real_attempt(agent, name, source, slug)
        if _kept(net, pid) is None:
            _approve_bundle(net, pid, header=False)
        return result
    monkeypatch.setattr(net, "attempt", attempt)
    _contribute(folder, "draft 1\n")
    net.progress.sync("game", force=True)
    assert judged and _kept(net, pid) == PROFILE
    assert KEY in json.loads((folder / saves.MANIFEST).read_text())["function_compilers"]
    _contribute(folder, "draft 2\n")
    net.progress.sync("game", force=True)
    _contribute(folder, "draft 3\n")
    net.progress.sync("game", force=True)
    assert _kept(net, pid) == PROFILE


def test_profiles_a_pull_changes_or_deletes_are_still_applied(project, monkeypatch):  # noqa: F811
    """Three-way against what the database rendered: the folder's own changes win, untouched entries stay as the
    database has them now."""
    net, folder, _ = project
    pid = net._project("game")["id"]
    other = {"vram": 4100, "function": "g", "toolchain": "gcc-2.7.2-kmc", "flags": ["-O2"]}
    with net.store.tx() as db:
        cfg = json.loads(db.execute("SELECT config FROM projects WHERE id=?", (pid,)).fetchone()[0])
        cfg["function_compilers"] = {KEY: PROFILE, "1:4100": other}
        db.execute("UPDATE projects SET config=? WHERE id=?", (json.dumps(cfg), pid))
    net.progress.sync("game", force=True)
    saved = json.loads((folder / saves.MANIFEST).read_text())["function_compilers"]
    assert saved == {KEY: PROFILE, "1:4100": other}
    # a pull changes f's flags and deletes g's profile
    changed = dict(PROFILE, flags=["-O0"])
    manifest(folder, function_compilers={KEY: changed}, instructions="pulled")
    net.progress.sync("game", force=True)
    cfg = json.loads(net.store.one("SELECT config FROM projects WHERE id=?", pid)["config"])
    assert cfg["function_compilers"] == {KEY: changed}
    assert cfg["instructions"] == "pulled"


# Putting back what imports dropped before the fix (app/lost_profiles.py)

RECORDED = {"toolchain": "sn-n64-272-0006", "flags": ["-G0", "-O2"]}


def _lost(net, pid, *, suggestion=True, ranges=()):
    """f matched under RECORDED with a private header; an old import then dropped both."""
    with net.store.tx() as db:
        cfg = json.loads(db.execute("SELECT config FROM projects WHERE id=?", (pid,)).fetchone()[0])
        cfg["compiler"] = {"toolchain": "gcc-2.7.2-kmc", "flags": ["-O2"]}
        cfg["compiler_ranges"] = list(ranges)
        cfg["suggestions"] = [{"id": 1, "status": "applied", **RECORDED,
                               "function_match": {"function": "f", "vram": 4096, "size": 4}}] if suggestion else []
        db.execute("UPDATE projects SET config=? WHERE id=?", (json.dumps(cfg), pid))
        db.execute("UPDATE functions SET rom_offset=4096,unit='local_source_9',status='matched',matched_source='good f',"
                   "best_source='good f',best_score=0 WHERE name='f'")


def _verdicts(net, monkeypatch, *, exact_under_recorded=True):
    from decompnet import match_bundle
    judged = []

    def status(_net, fn):
        return {"compiler": dict(RECORDED, timeout=20), "source": "good f", "header": "int own;"} if fn["name"] == "f" else None

    def verdict(proj, header, fn, source):
        own = compiler_for(json.loads(proj["config"]), fn["vram"], fn)
        judged.append((own["toolchain"], header))
        exact = own["toolchain"] == RECORDED["toolchain"] and header == "int own;" and exact_under_recorded
        return exact, 0 if exact else 2035, None
    monkeypatch.setattr(match_bundle, "status", status)
    monkeypatch.setattr(net, "_saved_match_verdict", verdict)
    return judged


def test_a_lost_profile_comes_back_after_its_match_judges_exact_under_it(project, monkeypatch):  # noqa: F811
    from decompnet.app import lost_profiles
    net, _, _ = project
    pid = net._project("game")["id"]
    _lost(net, pid)
    judged = _verdicts(net, monkeypatch)
    assert lost_profiles.restore(net, "game")["restored"] == ["f"]
    assert judged == [("gcc-2.7.2-kmc", ""), ("sn-n64-272-0006", "int own;")]  # today's settings first, then its own
    cfg = json.loads(net.store.one("SELECT config FROM projects WHERE id=?", pid)["config"])
    assert cfg["function_compilers"]["4096:4096"] == {"vram": 4096, "function": "f", **RECORDED}
    assert net._context(pid, "local_source_9")["header"] == "int own;"
    assert net._function("f", "game")["status"] == "matched"
    assert lost_profiles.candidates(net, net._project("game")) == []  # done: the next opening judges nothing


def test_a_lost_profile_stays_lost_when_its_match_is_not_exact_under_it(project, monkeypatch):  # noqa: F811
    from decompnet.app import lost_profiles
    net, _, _ = project
    pid = net._project("game")["id"]
    _lost(net, pid)
    _verdicts(net, monkeypatch, exact_under_recorded=False)
    assert lost_profiles.restore(net, "game") == {"restored": [], "not_exact": ["f"]}
    cfg = json.loads(net.store.one("SELECT config FROM projects WHERE id=?", pid)["config"])
    assert not cfg.get("function_compilers")
    assert net._function("f", "game")["status"] == "matched"  # nothing reopens here either


def test_a_setting_the_user_made_since_is_left_alone(project, monkeypatch):  # noqa: F811
    from decompnet.app import lost_profiles
    net, _, _ = project
    pid = net._project("game")["id"]
    judged = _verdicts(net, monkeypatch)
    _lost(net, pid, ranges=[{"start": 4000, "end": 5000, "toolchain": "gcc-2.7.2-kmc", "flags": ["-O1"]}])
    assert lost_profiles.restore(net, "game")["restored"] == []
    _lost(net, pid, suggestion=False)
    assert lost_profiles.restore(net, "game")["restored"] == []
    assert judged == []
