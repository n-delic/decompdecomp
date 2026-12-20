"""A real child owns permutation work while the app engine remains responsive."""

import threading
import time

import pytest

from decompnet.app import permuter_worker, workers
from decompnet.app.engine import RomNetwork
from decompnet.app.permuter_worker import PermuterWorker
from tests.test_loading import tiny_game


@pytest.fixture(autouse=True)
def restore_parent_worker_configuration():
    previous = workers.WORKERS
    yield
    workers.configure(previous)


def wait_for(check, seconds=10):
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        if check():
            return
        time.sleep(.05)
    raise AssertionError("the permuter worker did not reach the expected state")


def test_formatting_code_update_changes_worker_revision(tmp_path, monkeypatch):
    """permuter_formatting.py moved to decomprepair (0.3.0): the worker watches the library's file."""
    (tmp_path/'lib').mkdir()
    (tmp_path/'lib'/'permuter_formatting.py').write_text('formatting code')
    monkeypatch.setattr(permuter_worker, '__file__', str(tmp_path/'app'/'permuter_worker.py'))
    monkeypatch.setattr(permuter_worker, '_library', lambda: tmp_path/'lib')
    before = permuter_worker.revision()
    (tmp_path/'lib'/'permuter_formatting.py').write_text('updated formatting code, longer')
    assert permuter_worker.revision() != before


@pytest.mark.parametrize('module', ['argument_mask_repairs.py', 'inline_scheduling_repairs.py', 'loop_weight_repairs.py'])
def test_argument_capture_update_changes_worker_revision(tmp_path, monkeypatch, module):
    """These families live in decomprepair: an update to the library's file restarts the worker."""
    (tmp_path/'lib').mkdir()
    (tmp_path/'lib'/module).write_text('argument capture')
    monkeypatch.setattr(permuter_worker, '__file__', str(tmp_path/'app'/'permuter_worker.py'))
    monkeypatch.setattr(permuter_worker, '_library', lambda: tmp_path/'lib')
    before = permuter_worker.revision()
    (tmp_path/'lib'/module).write_text('updated argument capture')
    assert permuter_worker.revision() != before


def test_app_owned_code_update_changes_worker_revision(tmp_path, monkeypatch):
    (tmp_path/'app').mkdir()
    monkeypatch.setattr(permuter_worker, '__file__', str(tmp_path/'app'/'permuter_worker.py'))
    monkeypatch.setattr(permuter_worker, '_library', lambda: tmp_path/'lib')
    before = permuter_worker.revision()
    (tmp_path/'app'/'permute.py').write_text('updated permuter')
    assert permuter_worker.revision() != before


def test_child_configuration_applies_saved_match_recheck_pause(tmp_path, monkeypatch):
    import io
    import json

    from decompnet.app import engine

    net = RomNetwork(tmp_path / "decomp.db", tmp_path)
    monkeypatch.setattr(engine, "RomNetwork", lambda *_: net)
    monkeypatch.setattr(permuter_worker, "_worker_logging", lambda: None)

    def messages():
        for paused in (True, False):
            yield json.dumps({"action": "configure", "settings": {"saved_match_rechecks_paused": paused}})
            assert net.progress.matched_rechecks_paused is paused
        yield '{"action":"shutdown"}'

    monkeypatch.setattr(permuter_worker.sys, "stdin", messages())
    monkeypatch.setattr(permuter_worker.sys, "stdout", io.StringIO())
    permuter_worker.child("unused.db", str(tmp_path))


def test_permuter_restarts_without_replacing_the_app_engine(tmp_path, monkeypatch):
    monkeypatch.setenv("DECOMP_RUST_PERMUTER_WORKER", "off")
    internal = tmp_path / ".decomp"
    internal.mkdir()
    net = RomNetwork(internal / "decomp.db", tmp_path)
    tiny_game(net, functions=0)
    previous_workers=workers.WORKERS
    worker = net.permuter = PermuterWorker(net)
    try:
        worker.configure({"permuter_seconds": 9, "worker_threads": 1})
        worker.start("game")
        wait_for(lambda: worker.status("game") and "threads" in worker.status("game"))
        first = worker._process.pid
        assert net.project_row("game")["slug"] == "game"
        assert worker.repair_pass("game", threading.Event()).matched == 0

        original = worker._revision
        monkeypatch.setattr(permuter_worker, "revision", lambda: original + (("edited", 1, 1),))
        wait_for(lambda: worker._process and worker._process.pid != first and
                 worker.status("game") and "threads" in worker.status("game"))
        assert net.project_row("game")["slug"] == "game"

        worker._process.kill()
        wait_for(lambda: worker.status("game")["state"] == "stopped")
        assert net.project_row("game")["slug"] == "game"
    finally:
        worker.close()
        workers.configure(previous_workers)



def test_worker_diagnostics_have_timestamp_pid_revision_and_keep_stdout_json(tmp_path, monkeypatch):
    import json
    import re
    import subprocess
    import sys

    monkeypatch.setenv('HOME',str(tmp_path))
    monkeypatch.setenv('DECOMP_HOME',str(tmp_path/'data'))
    script = ("import json,sys; from decompnet.app.permuter_worker import _worker_logging,log; "
              "_worker_logging(); log.warning('Synthetic worker warning'); "
              "sys.stdout.write(json.dumps({'kind':'status','jobs':{}})); "
              "sys.excepthook(ValueError,ValueError('Synthetic worker failure'),None); "
              "sys.excepthook(SystemExit,SystemExit('Synthetic normal exit'),None)")
    result=subprocess.run([sys.executable,'-c',script],capture_output=True,text=True,timeout=10,check=True)
    assert json.loads(result.stdout)=={'kind':'status','jobs':{}}
    assert len(result.stdout.splitlines())==1
    assert re.search(r'\d{4}-\d\d-\d\d \d\d:\d\d:\d\d,\d{3} WARNING .*pid=\d+',result.stderr)
    assert 'Permuter worker starting:' in result.stderr and 'RetroReversing fork' in result.stderr
    assert 'Uncaught permuter worker error' in result.stderr
    assert 'Synthetic worker failure' in result.stderr
    assert 'Synthetic normal exit' not in result.stderr


@pytest.mark.parametrize('module', ['read_cache.py','metadata_rows.py','function_rows.py','candidate_scope.py','claim_stalls.py','match_bundle.py','network.py','compiler.py','compiler_processes.py','saved_compilation.py','app/engine/judging.py','app/wrapper_families.py','app/view_snapshots.py','app/code_coverage.py','app/progress.py','app/saves.py'])
def test_shared_contract_update_changes_worker_revision(tmp_path, monkeypatch, module):
    root=tmp_path/'decompnet'
    file=root/module
    file.parent.mkdir(parents=True,exist_ok=True)
    file.write_text('old')
    monkeypatch.setattr(permuter_worker,'__file__',str(root/'app/permuter_worker.py'))
    before=permuter_worker.revision()
    file.write_text('updated shared contract')
    assert permuter_worker.revision()!=before


@pytest.mark.parametrize('action', ['start', 'repair_pass'])
def test_child_shutdown_waits_for_owned_compiler_workspace_cleanup(tmp_path, monkeypatch, action):
    import io
    import json
    from concurrent.futures import ThreadPoolExecutor
    from types import SimpleNamespace

    from decompnet.app import engine, permute
    from decompnet.compiler import _workspace

    started, stopping, release, returned = (threading.Event() for _ in range(4))
    monkeypatch.setenv('DECOMP_COMPILER_TMPDIR', str(tmp_path/'compiler'))
    monkeypatch.setattr(engine, 'RomNetwork', lambda *a: SimpleNamespace(links={}))
    monkeypatch.setattr(permuter_worker, '_worker_logging', lambda: None)
    paths = []
    def work(stop):
        with _workspace('synthetic-worker-') as folder:
            from pathlib import Path
            paths.append(Path(folder))
            (paths[-1]/'compiler-output').write_text('synthetic')
            started.set()
            assert stop.wait(3)
            stopping.set()
            assert release.wait(3)
    def loop(self, slug, state):
        work(state.stop)
        state.state = 'stopped'
    def repair(self, slug, stop):
        work(stop)
        return permute.State(stop=stop)
    monkeypatch.setattr(permute.Permuter, '_loop', loop)
    monkeypatch.setattr(permute.Permuter, 'repair_pass', repair)
    def messages():
        yield json.dumps(dict(action=action, slug='game', ident=1))+'\n'
        assert started.wait(3)
        yield '{"action":"shutdown"}\n'
    monkeypatch.setattr(permuter_worker.sys, 'stdin', messages())
    monkeypatch.setattr(permuter_worker.sys, 'stdout', io.StringIO())
    def child():
        try:permuter_worker.child('unused.db', str(tmp_path))
        finally:returned.set()
    with ThreadPoolExecutor(1) as pool:
        pending = pool.submit(child)
        try:
            assert stopping.wait(3)
            assert not returned.wait(.1), 'Child returned while its compiler workspace was still in use'
        finally:release.set()
        pending.result(timeout=3)
    assert paths and not paths[0].exists()


def _setup_near_miss_game(tmp_path):
    internal = tmp_path / ".decomp"
    internal.mkdir(exist_ok=True)
    net = RomNetwork(internal / "decomp.db", tmp_path)
    tiny_game(net, functions=1)
    proj = net.project_row("game", sync=False)
    store = net.project_store(proj["id"])
    with store.tx() as db:
        db.execute(
            "UPDATE functions SET status='open', best_source='int func_0(void) { return 1; }', "
            "best_score=10, n_insns=10, permuted=0 WHERE project_id=?",
            (proj["id"],),
        )
    return net, proj, store


def _force_rust_eligible(monkeypatch):
    from decompnet.app import native_library, rust_permuter

    monkeypatch.delenv("DECOMP_RUST_PERMUTER_WORKER", raising=False)
    monkeypatch.setattr(rust_permuter, "lanes_enabled", lambda: True)
    monkeypatch.setattr(rust_permuter, "wants", lambda net, slug, **kw: True)
    monkeypatch.setattr(rust_permuter, "program", lambda: "/fake/decomp-mcp-gateway")
    monkeypatch.setattr(rust_permuter, "_lanes_supported", lambda exe: True)
    monkeypatch.setattr(native_library, "engine_library", lambda: "/fake/libdecomprepair_core.so")


def test_rust_permuter_worker_delegates_without_spawning_python_child(tmp_path, monkeypatch):
    """A Rust-eligible project runs in-app via `rust_permuter.run` without spawning `py-permuter-worker`,
    updates status counters live and at completion, and releases its claim."""
    from decompnet.app import matching_preflight, permute, rust_permuter, source_preparation

    net, proj, store = _setup_near_miss_game(tmp_path)
    _force_rust_eligible(monkeypatch)
    monkeypatch.setattr(source_preparation, "run", lambda *a, **kw: {"tested": 0})
    monkeypatch.setattr(permute.Permuter, "_repair_round", lambda *a, **kw: None)
    monkeypatch.setattr(matching_preflight, "run", lambda *a, **kw: {"tested": 0})

    calls = []
    seen_current = []
    release_turn = threading.Event()
    in_turn = threading.Event()

    def fake_rust_run(call_net, slug, name, minutes, max_variants, function_log, compiler_profiles=1, **kw):
        calls.append((slug, name, minutes, max_variants, compiler_profiles))
        function_log.progress({"tested": 5, "improvements": 1})
        in_turn.set()
        assert release_turn.wait(5)
        with store.tx() as db:
            db.execute("UPDATE functions SET status='matched', best_score=0 WHERE name=?", (name,))
        return {"function": name, "reason": "Matched", "tested": 12, "improvements": 1, "matched": True}

    monkeypatch.setattr(rust_permuter, "run", fake_rust_run)
    worker = net.permuter = PermuterWorker(net)
    try:
        worker.configure({"permuter_seconds": 30, "permuter_max_turns": 2, "worker_threads": 2})
        worker.start("game")
        assert worker._process is None  # py-permuter-worker was never spawned
        assert in_turn.wait(5)
        live = worker.status("game")
        assert live is not None
        seen_current.append(live["current"])
        assert live["tried"] == 1
        assert live["variants"] >= 5
        assert live["improved"] >= 1
        assert "func_0" in live["current"]
        release_turn.set()
        wait_for(lambda: worker.status("game")["matched"] == 1 and worker.status("game")["current"] == "")
        final = worker.status("game")
        assert final["tried"] == 1
        assert final["variants"] == 12
        assert final["improved"] == 1
        assert final["matched"] == 1
        assert worker._process is None
        assert len(calls) == 1 and calls[0][0] == "game" and calls[0][1] == "func_0"
        assert store.one("SELECT COUNT(*) AS n FROM claims")["n"] == 0
    finally:
        release_turn.set()
        worker.close()


def test_rust_permuter_unavailable_falls_back_to_python_permuter(tmp_path, monkeypatch):
    """When `rust_permuter.run` raises `Unavailable`, `Permuter._permute` falls back cleanly to Python."""
    from decompnet.app import matching_preflight, permute, rust_permuter

    net, proj, store = _setup_near_miss_game(tmp_path)
    _force_rust_eligible(monkeypatch)
    monkeypatch.setattr(matching_preflight, "run", lambda *a, **kw: {"tested": 0})
    monkeypatch.setattr(permute, "available", lambda: False)
    monkeypatch.setattr(permute, "ensure_available", lambda *a, **kw: False)

    rust_calls = []

    def fail_rust(*a, **kw):
        rust_calls.append(a[2])
        raise rust_permuter.Unavailable("gateway busy", tested=3, seconds=0.5)

    monkeypatch.setattr(rust_permuter, "run", fail_rust)
    python_mutated = []

    def fake_mutate(source, rng, focus, header=""):
        python_mutated.append(source)
        return "int func_0(void) { return 2; }" if len(python_mutated) == 1 else None

    monkeypatch.setattr(permute, "mutate", fake_mutate)

    p = permute.Permuter(net)
    p.seconds = 5
    scored = []
    monkeypatch.setattr(p, "_baseline", lambda *a, **kw: (10, 0))
    monkeypatch.setattr(p, "_local_order", lambda agent, pr, fn, st, fork, dl, best, src: (best, src))

    def fake_score(agent, pr, fn, source, best, fork):
        scored.append(source)
        return 0 if "return 2" in source else 10

    monkeypatch.setattr(p, "_score", fake_score)
    st = permute.State()
    agent = net.attribution_agent("permuter")
    fn = store.one("SELECT * FROM functions WHERE name='func_0'")
    p._permute(agent, proj, fn, st)

    assert rust_calls == ["func_0"]
    assert python_mutated
    assert any("return 2" in s for s in scored)
    assert st.tried == 1
    assert st.variants >= 4  # 3 from Unavailable + 1 Python variant
    assert st.matched == 1
    assert st.current == ""
    assert store.one("SELECT COUNT(*) AS n FROM claims")["n"] == 0


def test_rust_permuter_worker_opt_out_keeps_python_permuter(tmp_path, monkeypatch):
    """`DECOMP_RUST_PERMUTER_WORKER=off` keeps the `py-permuter-worker` child and skips Rust turns."""
    from decompnet.app import permute, rust_permuter

    net, proj, _ = _setup_near_miss_game(tmp_path)
    _force_rust_eligible(monkeypatch)
    monkeypatch.setenv("DECOMP_RUST_PERMUTER_WORKER", "off")
    assert not permute.rust_worker_enabled()
    assert not permute.rust_worker_eligible(net, "game")

    monkeypatch.setattr(rust_permuter, "run", lambda *a, **kw: pytest.fail("rust_permuter.run must not be called when opted out"))
    worker = net.permuter = PermuterWorker(net)
    try:
        worker.configure({"permuter_seconds": 5, "worker_threads": 1})
        worker.start("game")
        assert worker._process is not None
    finally:
        worker.close()


def test_rust_permuter_worker_stop_and_code_update_cancel_in_flight_turn(tmp_path, monkeypatch):
    """`stop(slug)` and `code_update()` cancel an in-flight Rust turn cleanly via `check_cancel` and release claims."""
    from decompnet.app import matching_preflight, permute, rust_permuter, source_preparation

    net, proj, store = _setup_near_miss_game(tmp_path)
    _force_rust_eligible(monkeypatch)
    monkeypatch.setattr(source_preparation, "run", lambda *a, **kw: {"tested": 0})
    monkeypatch.setattr(permute.Permuter, "_repair_round", lambda *a, **kw: None)
    monkeypatch.setattr(matching_preflight, "run", lambda *a, **kw: {"tested": 0})

    entered = threading.Event()
    cancelled = threading.Event()
    turn_count = [0]

    def blocking_rust_run(call_net, slug, name, minutes, max_variants, function_log, compiler_profiles=1, **kw):
        turn_count[0] += 1
        entered.set()
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            try:
                function_log.check_cancel()
            except BaseException:
                cancelled.set()
                raise
            time.sleep(0.02)
        return {"function": name, "reason": "Time or candidate limit reached", "tested": 1, "improvements": 0, "matched": False}

    monkeypatch.setattr(rust_permuter, "run", blocking_rust_run)
    worker = net.permuter = PermuterWorker(net)
    try:
        worker.configure({"permuter_seconds": 30, "permuter_max_turns": 10, "worker_threads": 1})
        worker.start("game")
        assert worker._process is None
        assert entered.wait(5)

        # Pause/resume via code_update cancels the in-flight Rust turn and resumes cleanly.
        with worker.code_update():
            assert cancelled.is_set()
            assert worker.status("game")["state"] == "update_wait"
            assert store.one("SELECT COUNT(*) AS n FROM claims")["n"] == 0
            entered.clear()
            cancelled.clear()

        # Resumed automatically after code_update
        assert entered.wait(5)
        assert turn_count[0] >= 2

        # Explicit stop cancels cleanly and releases claims
        worker.stop("game")
        assert cancelled.wait(5)
        wait_for(lambda: worker.status("game")["state"] == "stopped")
        assert worker.status("game")["current"] == ""
        assert store.one("SELECT COUNT(*) AS n FROM claims")["n"] == 0
        assert worker._process is None
    finally:
        worker.close()


def test_startup_race_promotes_child_project_to_rust_and_stops_python_worker(tmp_path, monkeypatch):
    """A project that started in `py-permuter-worker` while `libdecomprepair_core` was still building
    automatically promotes to `self._local` and shuts down `py-permuter-worker` once eligible."""
    from decompnet.app import matching_preflight, native_library, permute, rust_permuter, source_preparation

    net, proj, store = _setup_near_miss_game(tmp_path)
    _force_rust_eligible(monkeypatch)
    ready = [False]
    monkeypatch.setattr(native_library, "engine_library", lambda: "/fake/libdecomprepair_core.so" if ready[0] else None)
    monkeypatch.setattr(permuter_worker, "POLL_SECONDS", 0.05)
    monkeypatch.setattr(source_preparation, "run", lambda *a, **kw: {"tested": 0})
    monkeypatch.setattr(permute.Permuter, "_repair_round", lambda *a, **kw: None)
    monkeypatch.setattr(matching_preflight, "run", lambda *a, **kw: {"tested": 0})

    rust_ran = threading.Event()

    def fake_rust_run(call_net, slug, name, minutes, max_variants, function_log, compiler_profiles=1, **kw):
        rust_ran.set()
        with store.tx() as db:
            db.execute("UPDATE functions SET status='matched', best_score=0 WHERE name=?", (name,))
        return {"function": name, "reason": "Matched", "tested": 4, "improvements": 1, "matched": True}

    monkeypatch.setattr(rust_permuter, "run", fake_rust_run)
    worker = net.permuter = PermuterWorker(net)
    try:
        worker.configure({"permuter_seconds": 15, "permuter_max_turns": 2, "worker_threads": 2})
        worker.start("game")
        # Starts in py-permuter-worker because libdecomprepair_core is not built yet.
        assert worker._process is not None
        assert "game" not in worker._local_slugs
        assert "game" in worker.explicit
        assert worker.parent_threads(2) == 1

        # Simulate background build finishing: engine_library() is now present.
        ready[0] = True
        wait_for(lambda: worker._process is None and "game" in worker._local_slugs)
        assert rust_ran.wait(5)
        wait_for(lambda: worker.status("game") and worker.status("game")["matched"] == 1)
        assert "game" in worker.explicit
        assert worker.parent_threads(2) == 2
        assert workers.WORKERS == 2
    finally:
        worker.close()


def test_mixed_projects_promote_only_eligible_and_keep_python_worker(tmp_path, monkeypatch):
    """When one child-hosted project becomes Rust-eligible and another stays non-eligible, only the
    eligible project promotes to `self._local` while `py-permuter-worker` stays alive for the other."""
    from decompnet.app import matching_preflight, permute, rust_permuter, source_preparation

    internal = tmp_path / ".decomp"
    internal.mkdir(exist_ok=True)
    net = RomNetwork(internal / "decomp.db", tmp_path)
    tiny_game(net, slug="game_a", functions=0)
    tiny_game(net, slug="game_b", functions=0)
    _force_rust_eligible(monkeypatch)
    eligible_slugs: set[str] = set()
    monkeypatch.setattr(rust_permuter, "wants", lambda call_net, slug, **kw: slug in eligible_slugs)
    monkeypatch.setattr(permuter_worker, "POLL_SECONDS", 0.05)
    monkeypatch.setattr(source_preparation, "run", lambda *a, **kw: {"tested": 0})
    monkeypatch.setattr(permute.Permuter, "_repair_round", lambda *a, **kw: None)
    monkeypatch.setattr(matching_preflight, "run", lambda *a, **kw: {"tested": 0})

    worker = net.permuter = PermuterWorker(net)
    try:
        worker.configure({"permuter_seconds": 10, "worker_threads": 1})
        worker.start("game_a")
        worker.start("game_b")
        wait_for(lambda: worker.status("game_a") and worker.status("game_b") and worker._process is not None)
        child_pid = worker._process.pid

        # Only game_a becomes Rust-eligible.
        eligible_slugs.add("game_a")
        wait_for(lambda: "game_a" in worker._local_slugs)
        assert "game_b" not in worker._local_slugs
        assert worker._process is not None and worker._process.poll() is None
        assert worker._process.pid == child_pid
        assert worker.status("game_a") is not None
        assert worker.status("game_b") is not None and worker.status("game_b")["state"] == "running"
    finally:
        worker.close()


def test_promotion_waits_for_in_flight_run_task(tmp_path, monkeypatch):
    """Promotion does not interrupt an in-flight `run_task` (`self._replies` non-empty); once the
    task finishes, the eligible project promotes and `py-permuter-worker` shuts down."""
    import queue

    from decompnet.app import matching_preflight, native_library, permute, source_preparation

    internal = tmp_path / ".decomp"
    internal.mkdir(exist_ok=True)
    net = RomNetwork(internal / "decomp.db", tmp_path)
    tiny_game(net, functions=0)
    _force_rust_eligible(monkeypatch)
    ready = [False]
    monkeypatch.setattr(native_library, "engine_library", lambda: "/fake/libdecomprepair_core.so" if ready[0] else None)
    monkeypatch.setattr(permuter_worker, "POLL_SECONDS", 0.05)
    monkeypatch.setattr(source_preparation, "run", lambda *a, **kw: {"tested": 0})
    monkeypatch.setattr(permute.Permuter, "_repair_round", lambda *a, **kw: None)
    monkeypatch.setattr(matching_preflight, "run", lambda *a, **kw: {"tested": 0})

    worker = net.permuter = PermuterWorker(net)
    try:
        worker.configure({"permuter_seconds": 10, "worker_threads": 1})
        worker.start("game")
        wait_for(lambda: worker._process is not None and worker.status("game") is not None)
        child_pid = worker._process.pid

        # Simulate an in-flight run_task / repair_pass holding a reply slot.
        with worker._lock:
            worker._replies[999] = queue.Queue(maxsize=1)
        ready[0] = True
        # Give several poll cycles: must NOT promote or shut down while _replies is non-empty.
        time.sleep(0.25)
        assert worker._process is not None and worker._process.pid == child_pid
        assert "game" not in worker._local_slugs

        # Once the task completes, promotion proceeds and py-permuter-worker exits.
        with worker._lock:
            worker._replies.pop(999, None)
        wait_for(lambda: worker._process is None and "game" in worker._local_slugs)
    finally:
        worker.close()


def test_idle_python_worker_shuts_down_after_task_completes(tmp_path, monkeypatch):
    """A `py-permuter-worker` spawned only for a maintenance task shuts down once idle for
    `IDLE_PROCESS_SECONDS`, freeing memory and restoring parent worker threads."""
    internal = tmp_path / ".decomp"
    internal.mkdir(exist_ok=True)
    net = RomNetwork(internal / "decomp.db", tmp_path)
    tiny_game(net, functions=0)
    monkeypatch.setattr(permuter_worker, "POLL_SECONDS", 0.05)
    monkeypatch.setattr(permuter_worker, "IDLE_PROCESS_SECONDS", 0.15)

    worker = net.permuter = PermuterWorker(net)
    try:
        worker.configure({"worker_threads": 2})
        assert worker.repair_pass("game", threading.Event()).matched == 0
        assert worker._process is not None
        wait_for(lambda: worker._process is None and workers.WORKERS == 2)
        assert worker.parent_threads(2) == 2
        assert workers.WORKERS == 2
    finally:
        worker.close()


def test_ensure_waits_for_detached_worker_shutdown_without_overlap(tmp_path, monkeypatch):
    """`_ensure()` never spawns a second `py-permuter-worker` while a detached one is still shutting down."""
    monkeypatch.setenv("DECOMP_RUST_PERMUTER_WORKER", "off")
    internal = tmp_path / ".decomp"
    internal.mkdir(exist_ok=True)
    net = RomNetwork(internal / "decomp.db", tmp_path)
    tiny_game(net, functions=0)

    worker = net.permuter = PermuterWorker(net)
    draining_entered = threading.Event()
    allow_finish = threading.Event()
    spawns: list[int] = []
    overlap_detected = False
    real_popen = permuter_worker.subprocess.Popen
    real_stop_detached = worker._stop_detached
    live_procs: list = []

    def tracking_popen(*args, **kwargs):
        nonlocal overlap_detected
        if any(p.poll() is None for p in live_procs):
            overlap_detected = True
        proc = real_popen(*args, **kwargs)
        live_procs.append(proc)
        spawns.append(proc.pid)
        return proc

    def gated_stop_detached(proc):
        draining_entered.set()
        assert allow_finish.wait(5)
        real_stop_detached(proc)

    monkeypatch.setattr(permuter_worker.subprocess, "Popen", tracking_popen)
    try:
        worker.configure({"permuter_seconds": 5, "worker_threads": 1})
        worker.start("game")
        wait_for(lambda: worker._process is not None and worker.status("game") is not None)
        assert len(spawns) == 1
        first_pid = spawns[0]

        monkeypatch.setattr(worker, "_stop_detached", gated_stop_detached)
        stopper = threading.Thread(target=worker._stop_process, daemon=True)
        stopper.start()
        assert draining_entered.wait(5)

        # Concurrently request a new worker while the first is still draining.
        starter_done = threading.Event()

        def restart():
            worker.start("game")
            starter_done.set()

        starter = threading.Thread(target=restart, daemon=True)
        starter.start()
        # Give starter time to hit `_ensure()` and wait on `_stopped_cond`.
        time.sleep(0.15)
        assert not starter_done.is_set()
        assert len(spawns) == 1
        assert worker._process is None

        # Release the first worker's shutdown; the second must only spawn after the first exits.
        allow_finish.set()
        stopper.join(timeout=10)
        assert starter_done.wait(10)
        assert len(spawns) == 2
        assert spawns[1] != first_pid
        assert not overlap_detected
        assert live_procs[0].poll() is not None
        assert worker._process is not None and worker._process.poll() is None
    finally:
        allow_finish.set()
        monkeypatch.setattr(worker, "_stop_detached", real_stop_detached)
        worker.close()


def test_stop_detached_force_kills_unresponsive_worker_within_timeout(tmp_path, monkeypatch):
    """A hung `py-permuter-worker` that ignores `shutdown` and `SIGTERM` is force-killed cleanly."""
    import os
    import subprocess
    import sys

    internal = tmp_path / ".decomp"
    internal.mkdir(exist_ok=True)
    net = RomNetwork(internal / "decomp.db", tmp_path)
    tiny_game(net, functions=0)
    monkeypatch.setattr(permuter_worker, "STOP_SECONDS", 0.2)

    # Child ignores SIGTERM and never reads stdin or exits on its own.
    script = (
        "import signal, time; "
        "signal.signal(signal.SIGTERM, signal.SIG_IGN) if hasattr(signal, 'SIGTERM') else None; "
        "time.sleep(60)"
    )
    hung = subprocess.Popen(
        [sys.executable, "-c", script],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        start_new_session=os.name != "nt",
    )
    worker = net.permuter = PermuterWorker(net)
    try:
        worker.configure({"worker_threads": 2})
        workers.configure(1)
        with worker._lock:
            worker._process = hung
            detached = worker._detach_process()
        started = time.monotonic()
        worker._stop_detached(detached)
        elapsed = time.monotonic() - started
        assert hung.poll() is not None
        assert elapsed < 5.0
        assert not worker._draining
        assert workers.WORKERS == 2
    finally:
        if hung.poll() is None:
            hung.kill()
            hung.wait()
        worker.close()


def test_release_repairs_handoff_skips_python_worker_when_rust_eligible(tmp_path, monkeypatch):
    """For Rust-eligible projects, `release_repairs.handoff` runs `deep_permuter.run` directly on
    `rust-deep-lanes` instead of waking `py-permuter-worker` via `maintenance_tasks.deep_run`."""
    from types import SimpleNamespace

    from decompnet.app import deep_permuter, maintenance_tasks, release_repairs

    net, proj, store = _setup_near_miss_game(tmp_path)
    _force_rust_eligible(monkeypatch)
    monkeypatch.setenv("DECOMP_HANDOFF_GAP_SECONDS", "0")
    worker = net.permuter = PermuterWorker(net)

    ran_in_app = threading.Event()
    seen = []

    def fake_deep_run(call_net, slug, name, minutes, budget, log):
        seen.append((slug, name, budget))
        ran_in_app.set()
        return {"matched": False, "tested": 1}

    monkeypatch.setattr(deep_permuter, "run", fake_deep_run)
    monkeypatch.setattr(
        maintenance_tasks,
        "deep_run",
        lambda *a, **kw: pytest.fail("maintenance_tasks.deep_run must not wake py-permuter-worker for Rust-eligible projects"),
    )

    class _ImmediateJobs:
        jobs: dict = {}

        def start(self, label, work, **kw):
            class _Log:
                def progress(self, fields):
                    pass

                def check_cancel(self):
                    pass

            work(_Log())
            return "job-1"

    net.deep_sweeps = SimpleNamespace(jobs=_ImmediateJobs(), active={})
    try:
        fn = store.one("SELECT * FROM functions WHERE name='func_0'")
        reply = release_repairs.handoff(net, "game", fn)
        assert "CPU handoff queued" in reply
        assert ran_in_app.is_set()
        assert seen == [("game", "func_0", 6)]
        assert worker._process is None
    finally:
        worker.close()


def test_a_failed_watch_pass_does_not_end_the_watch(tmp_path, monkeypatch):
    """An error report: one pass of the watch thread raised and the thread ended, so the worker stopped getting
    links, promotions and its idle stop. A failed pass is logged and the next poll runs."""
    internal = tmp_path / ".decomp"
    internal.mkdir(exist_ok=True)
    net = RomNetwork(internal / "decomp.db", tmp_path)
    tiny_game(net, functions=0)
    monkeypatch.setattr(permuter_worker, "POLL_SECONDS", 0.02)
    worker = PermuterWorker(net)
    passes = []

    def watch_once(state):
        passes.append(1)
        if len(passes) == 1:
            raise SystemError("Objects/tupleobject.c:909: bad argument to internal function")
    monkeypatch.setattr(worker, "_watch_once", watch_once)
    watcher = threading.Thread(target=worker._watch, daemon=True)
    watcher.start()
    try:
        wait_for(lambda: len(passes) >= 3)
    finally:
        worker._closed.set()
        watcher.join(5)
        worker.close()


def test_reader_ends_quietly_when_a_stop_closes_the_childs_output():
    """An error report: the reader thread died with "I/O operation on closed file" when _stop_detached closed the
    child's stdout while it was still reading."""
    import io
    from types import SimpleNamespace
    stdout = io.BytesIO(b'{"kind": "noise"}\n')
    stdout.close()
    worker = PermuterWorker.__new__(PermuterWorker)
    worker._lock = threading.RLock()
    worker._process = object()  # already replaced: the reader only stops
    worker._read(SimpleNamespace(stdout=stdout))
