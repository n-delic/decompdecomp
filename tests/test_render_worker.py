"""Progress-folder renders in processes of their own (app/render_worker.py), through the ordinary publish path."""
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from decompnet.app import render_worker, saves, source_runtime, tools
from decompnet.app.agents import Manager, Session
from decompnet.network import NetworkError
from tests.test_progress import project  # noqa: F401  (the fixture)
from tests.test_source_runtime import make_app, worker_checkouts


@pytest.fixture
def workers(project, tmp_path):  # noqa: F811
    net, folder, judged = project
    renderers = render_worker.Renderers(net, tmp_path / "internal", 1)
    net.progress.renderers = renderers
    yield net, folder, renderers
    renderers.stop()
    net.progress.renderers = None


def change(net):
    with net.store.tx() as db:
        db.execute("UPDATE functions SET best_source='int f(void) { return 1; }',best_score=7 WHERE name='f'")
        db.execute("UPDATE functions SET status='matched',matched_source='void g(void) {}',best_source=NULL "
                   "WHERE name='g'")


def test_a_publish_renders_in_a_worker(workers):
    net, folder, renderers = workers
    change(net)
    assert saves.Autosave(net).run_once() == ["game"]
    assert (folder / "best/f.c").read_text() == "int f(void) { return 1; }\n"
    assert (folder / "src/g.c").read_text() == "void g(void) {}\n"
    assert "g" in json.loads((folder / saves.MANIFEST).read_text())["functions"]
    assert renderers.served >= 1 and renderers.fallbacks == 0
    assert saves.Autosave(net).run_once() == []  # nothing new: nothing written


def test_without_a_worker_the_app_renders_as_before(workers, monkeypatch):
    net, folder, renderers = workers

    def down(*args, **kwargs):
        raise render_worker.Unavailable("no worker")
    monkeypatch.setattr(renderers, "render", down)
    change(net)
    assert saves.Autosave(net).run_once() == ["game"]
    assert (folder / "src/g.c").read_text() == "void g(void) {}\n"


def test_a_worker_that_died_is_replaced(workers):
    net, folder, renderers = workers
    renderers.render("game", folder, full=True)
    renderers.workers[0].process.kill()
    renderers.workers[0].process.wait()
    files, counts = renderers.render("game", folder, full=True)
    assert saves.MANIFEST in files and renderers.served == 2


def test_a_renders_expected_errors_come_back_as_themselves(workers):
    net, folder, renderers = workers
    with pytest.raises(NetworkError):
        renderers.render("no-such-project", folder, full=True)
    assert renderers.fallbacks == 0


def test_the_worker_renders_what_the_app_would(workers):
    net, folder, renderers = workers
    change(net)
    with net.progress.view():
        here, here_counts = saves._render(net, "game", write_readme=False)
        part_here = saves._render_partial(net, net._project("game"), folder, ["g"], headers=True, write_readme=False)
    there, there_counts = renderers.render("game", folder, full=True)
    part_there = renderers.render("game", folder, full=False, names=["g"], headers=True)

    def same(a, b):
        a, b = dict(a), dict(b)
        ma, mb = json.loads(a.pop(saves.MANIFEST)), json.loads(b.pop(saves.MANIFEST))
        ma.pop("saved_at"), mb.pop("saved_at")  # (the time of each render)
        return a == b and ma == mb
    assert same(here, there) and here_counts == there_counts
    assert same(part_here[0], part_there[0]) and part_here[1] == part_there[1]


@pytest.mark.parametrize("update_kind", ["source-update", "local-edit"])
def test_reload_finishes_the_save_and_preserves_the_running_agent(project, tmp_path, monkeypatch, update_kind):  # noqa: F811
    net, folder, _ = project
    worker_path = "src/decompnet/app/render_worker_child.py"
    original = render_worker.WORKER_SOURCE.read_text()
    before_reply = "        out.write(json.dumps(reply).encode()"
    assert before_reply in original
    began = tmp_path / "old-worker-has-rendered"
    finish = tmp_path / "old-worker-can-reply"
    updated = tmp_path / "new-worker-has-rendered"
    old_source = original.replace(before_reply, f"""        Path({str(began)!r}).touch()
        import time
        deadline = time.monotonic() + 30
        while not Path({str(finish)!r}).exists() and time.monotonic() < deadline:
            time.sleep(0.02)
{before_reply}""")
    new_source = original.replace(before_reply, f"        Path({str(updated)!r}).touch()\n{before_reply}")
    source, staged, revision = worker_checkouts(tmp_path, worker_path, old_source, new_source)
    monkeypatch.setattr(render_worker, "WORKER_SOURCE", source / worker_path)
    monkeypatch.setenv("DECOMP_RUST_RENDER_WORKER", "off")
    monkeypatch.setenv("DECOMP_LIVE_RELOAD", "0" if update_kind == "source-update" else "1")
    monkeypatch.setattr(source_runtime.edition, "CHECKOUT_ROOT", source)
    monkeypatch.setattr(source_runtime, "validate", lambda *args: (source, "git"))

    app = make_app(tmp_path)
    app.net = net
    app.manager = manager = Manager(net, app.home, "http://localhost/mcp")
    renderers = render_worker.Renderers(net, app.home, 1)
    net.progress.renderers = renderers
    agent, token = net.local_agent("render-reload-helper")
    session = Session("helper", "api", "Render reload helper", "game", agent.name, {}, state="working")
    manager.sessions[session.id] = session
    manager.assignments[agent.id] = session.slug
    session_id = manager._session_begin(session)
    runtime = source_runtime.Runtime(app)
    monkeypatch.setattr(runtime, "prepare", lambda *args: staged)
    monkeypatch.setattr(runtime, "drain", lambda: pytest.fail("the app must stay running"))
    tools.build_mcp(net, lambda ctx: (agent, session.slug), observe=manager.record_agent)

    def claims():
        return json.loads(tools.call(net, net.authenticate(token), session.slug, "get_claims", {}))["claims"]

    autosave = saves.Autosave(net)
    try:
        with ThreadPoolExecutor(max_workers=1) as agent_loop, ThreadPoolExecutor(max_workers=1) as saving:
            session.thread = agent_loop.submit(threading.current_thread).result(timeout=5)
            agent_loop.submit(net.claim_row, agent, "game", "f").result(timeout=5)
            held = agent_loop.submit(claims).result(timeout=5)
            assert held[0]["function"] == "f" and held[0]["claim_token"]
            change(net)
            pending = saving.submit(autosave.run_once)
            try:
                deadline = time.monotonic() + 15
                while not began.exists() and not pending.done() and time.monotonic() < deadline:
                    time.sleep(0.05)
                assert began.exists() and not pending.done()
                old_worker = renderers.workers[0].process

                if update_kind == "source-update":
                    runtime.run(source, "git", "uv", tmp_path, "example/repo")
                    assert runtime.job["state"] == "done", runtime.job
                    assert app.build_id == revision
                else:
                    edited = (source / worker_path).with_suffix(".tmp")
                    edited.write_text(new_source)
                    edited.replace(source / worker_path)
                assert not pending.done() and old_worker.poll() is None
                assert not (folder / "src/g.c").exists()
                assert agent_loop.submit(claims).result(timeout=5) == held
            finally:
                finish.touch()

            assert pending.result(timeout=15) == ["game"]
            assert (folder / "src/g.c").read_text() == "void g(void) {}\n"
            assert "g" in json.loads((folder / saves.MANIFEST).read_text())["functions"]
            assert renderers.served == 1 and not updated.exists()
            with net.store.tx() as db:
                db.execute("UPDATE functions SET best_source='int f(void) { return 2; }' WHERE name='f'")
            assert autosave.run_once() == ["game"]
            assert (folder / "best/f.c").read_text() == "int f(void) { return 2; }\n"
            assert updated.exists() and renderers.workers[0].process.pid != old_worker.pid
            assert old_worker.poll() == 0 and renderers.served == 2 and renderers.fallbacks == 0

            assert agent_loop.submit(claims).result(timeout=5) == held
            assert agent_loop.submit(threading.current_thread).result(timeout=5) is session.thread
            assert manager.sessions[session.id] is session and session.state == "working" and not session.stop.is_set()
            sessions = net.project_store("game").all("SELECT id, ended_at FROM helper_sessions WHERE helper_id=?", session.id)
            assert [dict(row) for row in sessions] == [{"id": session_id, "ended_at": None}]
    finally:
        renderers.stop()
        net.progress.renderers = None


def _strip_saved_at(manifest_text: str) -> str:
    lines = manifest_text.splitlines(keepends=True)
    return "".join(line for line in lines if not line.startswith(' "saved_at": '))


def test_rust_render_saves_byte_for_byte_parity(workers, monkeypatch):
    net, folder, renderers = workers
    monkeypatch.delenv("DECOMP_MCP_GATEWAY", raising=False)
    if render_worker._gateway_exe() is None:
        pytest.skip("decomp-mcp-gateway render-saves not built")
    proj = net._project("game")
    pid = proj["id"]
    agent, _ = net.local_agent("parity-agent")
    store = net.project_store(pid)
    big_matched = "/* " + ("m" * 700) + " */\nint big_m(void) { return 42; }"
    big_best = "/* " + ("b" * 700) + " */\nint big_b(void) { return 7; }\n"
    long_name = "templ_" + ("x" * 250)
    with store.tx() as db:
        db.execute(
            "UPDATE functions SET best_source='int f(void) { return 1; }', best_score=7, best_agent_id=? WHERE name='f'",
            (agent.id,),
        )
        db.execute(
            "UPDATE functions SET status='matched', matched_source=?, matched_agent_id=?, readable=1, best_source=NULL "
            "WHERE name='g'",
            (big_matched, agent.id),
        )
        db.execute(
            "INSERT INTO functions(project_id,name,unit,vram,size,target,relocs,status,best_source,best_score,best_agent_id,meta) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            (pid, long_name, "local_source_t", 0x80002000, 16, b"\x00" * 16, "[]", "open", big_best, 12, agent.id, "{}"),
        )
        db.execute(
            "INSERT INTO functions(project_id,name,unit,vram,size,target,relocs,status,meta) "
            "VALUES(?,?,?,?,?,?,?,?,?)",
            (pid, "asm_fn", "main", 0x80003000, 12, b"\x00" * 12, "[]", "asm",
             json.dumps({"asm_code": True, "not_c": "hand-written", "gone": True, "ignored": 1})),
        )
        db.execute(
            "INSERT INTO functions(project_id,name,unit,rom_offset,vram,size,target,relocs,status,meta) "
            "VALUES(?,?,?,?,?,?,?,?,?,?)",
            (pid, "rec_fn", "main", 0x100, 0x80004000, 8, b"\x01\x02\x03\x04\x05\x06\x07\x08", "[]", "open",
             json.dumps({"found_after_split": True})),
        )
        # Private unit context + updated common context.
        next_ver = (db.execute("SELECT COALESCE(MAX(version),0) FROM context_versions WHERE project_id=?", (pid,)).fetchone()[0]) + 1
        db.execute(
            "INSERT INTO context_versions(project_id,version,header,agent_id,message,created_at,unit) "
            "VALUES(?,?,?,?,?,?,?)",
            (pid, next_ver, "typedef int local_t;\n", agent.id, "local", 1700000001.5, "local_source_t"),
        )
        # Notes with Unicode, floats, and handoff_inputs.
        g_id = db.execute("SELECT id FROM functions WHERE project_id=? AND name='g'", (pid,)).fetchone()[0]
        db.execute(
            "INSERT INTO notes(project_id,function_id,agent_id,text,created_at,score_before,score_after,handoff_inputs) "
            "VALUES(?,?,?,?,?,?,?,?)",
            (pid, g_id, agent.id, "caf\u00e9 \u2014 \u2713 \U0001f600", 1700000002.25, 100, 0, "hint-1"),
        )
        # Custom symbol, auto symbol, global type & description.
        db.execute(
            "INSERT INTO symbols(project_id,name,address,size,kind,c_type,type_source,description,polished) "
            "VALUES(?,?,?,?,?,?,?,?,?)",
            (pid, "gPlayer", 0x80010000, 4, "data", "s32", "manual", "Player state", 1),
        )
        db.execute(
            "INSERT INTO symbols(project_id,name,address,size,kind) VALUES(?,?,?,?,?)",
            (pid, "D_80010004", 0x80010004, 4, "data"),
        )
        # Accepted knowledge + support/evidence.
        db.execute(
            "INSERT INTO knowledge(project_id,text,status,created_at) VALUES(?,?,?,?)",
            (pid, "Use s32 for loop counters", "accepted", 1700000003.0),
        )
        kid = db.execute("SELECT last_insert_rowid()").fetchone()[0]
        db.execute(
            "INSERT INTO knowledge_support(knowledge_id,agent_id,model,created_at) VALUES(?,?,?,?)",
            (kid, agent.id, "gpt-5", 1700000003.0),
        )
        db.execute(
            "INSERT INTO knowledge_evidence(knowledge_id,agent_id,text,created_at) VALUES(?,?,?,?)",
            (kid, agent.id, "Verified on g", 1700000003.0),
        )
        # Verification bundle entry (packed via large_text_storage).
        from decompnet import match_bundle
        db.execute(match_bundle.SCHEMA)
        from decompnet.large_text_storage import install
        install(db, ("verified_matches",))
        details = {
            "format": 1,
            "verdict": "exact",
            "source_sha256": match_bundle.digest(big_matched),
            "header_sha256": match_bundle.digest("typedef int s32;\n"),
            "compiler": {"toolchain": "gcc-2.7.2-kmc"},
            "recorded_at": 1700000004.5,
        }
        db.execute(
            "INSERT INTO verified_matches VALUES(?,?,?,?,?)",
            (g_id, 1, json.dumps(details), big_matched, "typedef int s32;\n"),
        )

    names = ["f", "g", long_name]
    for headers in (False, True):
        with net.progress.view():
            py_files, py_counts = saves._render_partial(
                net, net._project("game"), folder, names, headers=headers, write_readme=False,
            )
        rs_files, rs_counts = renderers.render("game", folder, full=False, names=names, headers=headers)
        assert rs_counts == py_counts
        assert set(rs_files.keys()) == set(py_files.keys())
        for key in py_files:
            if key == saves.MANIFEST:
                assert _strip_saved_at(rs_files[key]) == _strip_saved_at(py_files[key])
                # Also verify split files (decompdecomp.json, notes.json, verification.json) byte-for-byte.
                py_split = saves.split_manifest(py_files[key])
                rs_split = saves.split_manifest(rs_files[key])
                assert set(rs_split.keys()) == set(py_split.keys())
                for sname in py_split:
                    if sname == saves.MANIFEST:
                        assert _strip_saved_at(rs_split[sname]) == _strip_saved_at(py_split[sname])
                    else:
                        assert rs_split[sname] == py_split[sname]
            else:
                assert rs_files[key] == py_files[key]

    assert renderers.rust_served == 2
    assert renderers.rust_fallbacks == 0
    # Zero py-render-worker Python fallback processes were ever spawned!
    assert all(w.process is None for w in renderers.workers)


def test_rust_render_worker_opt_out_and_full_fallback(workers, monkeypatch):
    net, folder, renderers = workers
    monkeypatch.delenv("DECOMP_MCP_GATEWAY", raising=False)
    if render_worker._gateway_exe() is None:
        pytest.skip("decomp-mcp-gateway render-saves not built")
    change(net)

    # Default on: partial render runs in Rust without spawning py-render-worker.
    files, counts = renderers.render("game", folder, full=False, names=["g"])
    assert saves.MANIFEST in files and "src/g.c" in files
    assert counts["matched"] == 1
    assert renderers.rust_served == 1
    assert renderers.workers[0].process is None

    # full=True falls back lazily to py-render-worker.
    full_files, full_counts = renderers.render("game", folder, full=True)
    assert saves.MANIFEST in full_files and full_counts == counts
    assert renderers.workers[0].process is not None
    assert renderers.rust_served == 1

    # Opt-out via DECOMP_RUST_RENDER_WORKER=off routes even partial renders to py-render-worker.
    monkeypatch.setenv("DECOMP_RUST_RENDER_WORKER", "off")
    off_files, off_counts = renderers.render("game", folder, full=False, names=["f"])
    assert "best/f.c" in off_files and off_counts == counts
    assert renderers.rust_served == 1


def test_python_fallback_worker_shuts_down_when_idle(workers, monkeypatch):
    net, folder, renderers = workers
    monkeypatch.setattr(render_worker, "IDLE_SECONDS", 0.25)
    change(net)

    # Full render spawns py-render-worker lazily.
    renderers.render("game", folder, full=True)
    proc = renderers.workers[0].process
    assert proc is not None and proc.poll() is None

    # Idle timer reaps the Python worker once IDLE_SECONDS elapse.
    deadline = time.monotonic() + 3.0
    while (renderers.workers[0].process is not None or proc.poll() is None) and time.monotonic() < deadline:
        time.sleep(0.05)
    assert renderers.workers[0].process is None
    assert proc.poll() is not None

    # A subsequent full render transparently respawns a fresh worker.
    files, _ = renderers.render("game", folder, full=True)
    assert saves.MANIFEST in files
    assert renderers.workers[0].process is not None
    assert renderers.workers[0].process.pid != proc.pid


def test_rust_render_lists_build_copies_as_python_does(workers, monkeypatch, tmp_path):
    """A full repository's save keeps no copy of a match its build holds as the same C (build_copies.py). The Rust
    render listed every match with its C and no `build`, so each save dropped every mark and every progress commit
    wrote ~2,000 matches' C back under the project's lock."""
    import shutil
    net, folder, renderers = workers
    monkeypatch.delenv("DECOMP_MCP_GATEWAY", raising=False)
    if render_worker._gateway_exe() is None:
        pytest.skip("decomp-mcp-gateway render-saves not built")
    big = "/* " + ("m" * 700) + " */\nvoid g(void) {}"  # (stored packed: the Rust render reads the payload)
    with net.store.tx() as db:
        db.execute("UPDATE functions SET status='matched',matched_source=?,best_source=NULL WHERE name='g'", (big,))
        db.execute("UPDATE functions SET status='matched',matched_source='int f(void) { return 1; }',"
                   "best_source=NULL WHERE name='f'")
    root = tmp_path / "repo"
    (root / "src" / "main").mkdir(parents=True)
    shutil.copytree(folder, root / "progress")
    (root / "build.py").write_text("")
    (root / "build.json").write_text(json.dumps({"functions": [
        {"name": "g", "seg": "main"}, {"name": "f", "c": "src/main/f_edited.c"}]}))
    # g: the build's copy is the match (the sync's own wrapping aside); f: someone edited the build's copy
    (root / "src/main/g.c").write_text('#include "decompdecomp_sync_0a1b.h"\n#line 1 "func.c"\n' + big + "\n")
    (root / "src/main/f_edited.c").write_text("int f(void) { return 2; }\n")
    target = root / "progress"
    # (the project's revision counter ahead of the folder's: the Rust render read only the settings' older value)
    from decompnet.app import project_counters
    project_counters.update(net, net._project("game"), project_counters.REVISION, lambda value: 41)
    for names in (["g", "f"], []):
        py_files, py_counts = saves._render_partial(net, net._project("game"), target, names, write_readme=False)
        rs_files, rs_counts = renderers.render("game", target, full=False, names=names)
        assert rs_counts == py_counts and set(rs_files) == set(py_files)
        assert _strip_saved_at(rs_files[saves.MANIFEST]) == _strip_saved_at(py_files[saves.MANIFEST])
        assert all(rs_files[key] == py_files[key] for key in py_files if key != saves.MANIFEST)
        functions = json.loads(rs_files[saves.MANIFEST])["functions"]
        assert functions["g"]["build"] == "src/main/g.c" and "build" not in functions["f"]
    rs_files, _ = renderers.render("game", target, full=False, names=["g", "f"])
    assert "src/g.c" not in rs_files and "src/f.c" in rs_files
    assert renderers.rust_served >= 3 and renderers.rust_fallbacks == 0
    assert all(w.process is None for w in renderers.workers)
