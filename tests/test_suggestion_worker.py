"""Accepting waiting compiler suggestions in a process of its own (app/suggestion_worker.py): the app's job mirrors the
child's log and progress, Stop reaches it, what follows a match runs in the app, and a child that can't start leaves
the batch to the app."""
import io
import subprocess
import sys
import textwrap
import threading
from types import SimpleNamespace

import pytest

from decompnet.app import function_profile_suggestions, suggestion_worker
from decompnet.network import NetworkError


class JobLog:
    """The job log the app gives a batch: lines, progress and a Stop that raises."""

    def __init__(self):
        self.lines, self.progresses = [], []
        self.cancel_event = threading.Event()

    def __call__(self, line):
        self.check_cancel()
        self.lines.append(line)

    def progress(self, value):
        self.check_cancel()
        self.progresses.append(value)

    def check_cancel(self):
        if self.cancel_event.is_set():
            raise RuntimeError("cancelled")


def _script(body):
    """A stand-in child: the real protocol, none of the engine."""
    code = textwrap.dedent("""
        import json, sys
        def emit(**m): print(json.dumps(m), flush=True)
        start = json.loads(sys.stdin.readline())
    """) + textwrap.dedent(body)
    return lambda net, slug: subprocess.Popen([sys.executable, "-c", code], stdin=subprocess.PIPE,
                                              stdout=subprocess.PIPE, bufsize=0)


def test_the_app_mirrors_the_childs_log_progress_and_result():
    spawn = _script("""
        emit(kind="log", line="1/2: suggestion #5: applied")
        emit(kind="progress", value={"phase": "Applying waiting suggestions", "done": 1, "total": 2})
        emit(kind="result", value={"applied": 1, "skipped": 1, "results": [{"id": 5, "applied": True, "reason": None}]})
    """)
    log = JobLog()
    net = SimpleNamespace(store=SimpleNamespace(path="x"), workspace=".")
    result = suggestion_worker.run(net, "game", log, spawn=spawn)
    assert result["applied"] == 1 and result["results"][0]["id"] == 5
    assert log.lines == ["1/2: suggestion #5: applied"] and log.progresses[0]["done"] == 1


def test_what_follows_a_match_runs_in_the_app(monkeypatch):
    from decompnet.app import autopilot_worker
    seen = []
    monkeypatch.setattr(autopilot_worker, "handle", lambda net, state, message: seen.append(message["kind"]))
    outcome = {}
    suggestion_worker.handle(SimpleNamespace(), JobLog(), outcome, {"kind": "match", "pid": 1, "fid": 2})
    suggestion_worker.handle(SimpleNamespace(), JobLog(), outcome, {"kind": "effects", "pid": 1})
    assert seen == ["match", "effects"] and outcome == {}


def test_the_childs_errors_come_back_as_the_jobs_errors():
    net = SimpleNamespace()
    with pytest.raises(NetworkError, match="not installed"):
        suggestion_worker.run(net, "game", JobLog(),
                              spawn=_script('emit(kind="error", message="toolchain is not installed", network=True)'))
    with pytest.raises(RuntimeError, match="boom"):
        suggestion_worker.run(net, "game", JobLog(),
                              spawn=_script('emit(kind="error", message="boom", network=False)'))


def test_a_child_that_dies_midway_says_what_is_saved():
    spawn = _script('emit(kind="log", line="1/2: suggestion #5: applied")\nsys.exit(3)')
    with pytest.raises(NetworkError, match="applied are saved"):
        suggestion_worker.run(SimpleNamespace(), "game", JobLog(), spawn=spawn)


def test_a_child_that_never_started_leaves_the_batch_to_the_app(monkeypatch):
    with pytest.raises(suggestion_worker.Unavailable):
        suggestion_worker.run(SimpleNamespace(), "game", JobLog(), spawn=_script("sys.exit(1)"))

    def cannot(net, slug):
        raise OSError("no such interpreter")
    ran = []
    monkeypatch.setenv("DECOMP_SUGGESTION_PROCESS", "1")
    monkeypatch.setattr(suggestion_worker, "_spawn", cannot)
    monkeypatch.setattr(function_profile_suggestions, "accept_all",
                        lambda net, slug, log: ran.append(slug) or {"applied": 0, "skipped": 0, "results": []})
    net = SimpleNamespace(fork_slug=lambda slug: None)
    assert suggestion_worker.accept_all(net, "game", JobLog())["applied"] == 0 and ran == ["game"]


def test_stop_reaches_the_child_and_the_job_ends_cancelled():
    spawn = _script("""
        emit(kind="log", line="started")
        for line in sys.stdin:
            if json.loads(line).get("action") == "stop":
                emit(kind="cancelled")
                break
    """)
    log = JobLog()
    threading.Timer(0.5, log.cancel_event.set).start()
    with pytest.raises(RuntimeError, match="cancelled"):
        suggestion_worker.run(SimpleNamespace(), "game", log, spawn=spawn)


def test_the_batch_stays_in_the_app_where_a_worker_cannot_run_it(monkeypatch):
    monkeypatch.setenv("DECOMP_SUGGESTION_PROCESS", "1")
    plain = SimpleNamespace(fork_slug=lambda slug: None, links={})
    assert suggestion_worker.wanted(plain, "game")
    assert not suggestion_worker.wanted(SimpleNamespace(fork_slug=lambda slug: "fork", links={}), "game")
    assert not suggestion_worker.wanted(SimpleNamespace(fork_slug=lambda slug: None, links={"game": 1}), "game")
    assert not suggestion_worker.wanted(SimpleNamespace(fork_slug=lambda slug: None, suggestion_child=True), "game")
    assert not suggestion_worker.wanted(SimpleNamespace(fork_slug=lambda slug: None, autopilot_child=True), "game")
    monkeypatch.setenv("DECOMP_SUGGESTION_PROCESS", "0")
    assert not suggestion_worker.wanted(plain, "game")


def _serve(monkeypatch, accept, lines=()):
    from decompnet.app import autopilot_worker
    monkeypatch.setattr(autopilot_worker, "configure", lambda net, settings: None)
    monkeypatch.setattr(autopilot_worker, "forward_effects", lambda net, emit: None)
    monkeypatch.setattr(function_profile_suggestions, "accept_all", accept)
    sent = []
    suggestion_worker.serve(SimpleNamespace(), {"slug": "game"}, io.StringIO("".join(lines)), sent.append)
    return sent


def test_the_child_sends_the_batchs_log_progress_and_result(monkeypatch):
    def accept(net, slug, log):
        log("1/1: suggestion #5: applied")
        log.progress({"phase": "Applying waiting suggestions", "done": 1, "total": 1})
        return {"applied": 1, "skipped": 0, "results": []}
    # (an empty stdin ends the control thread, which sets Stop only once the batch has had its say)
    sent = _serve(monkeypatch, accept)
    kinds = [m["kind"] for m in sent]
    assert kinds[-1] == "result" and "log" in kinds and "progress" in kinds
    assert sent[-1]["value"]["applied"] == 1


def test_the_child_ends_a_stopped_batch_as_cancelled_and_reports_errors(monkeypatch):
    def stopped(net, slug, log):
        log.cancel_event.set()
        log.check_cancel()
    assert _serve(monkeypatch, stopped)[-1] == {"kind": "cancelled"}

    def refused(net, slug, log):
        raise NetworkError("Project not found; reopen it and try again.")
    last = _serve(monkeypatch, refused)[-1]
    assert last["kind"] == "error" and last["network"] is True and "Project not found" in last["message"]

    def broken(net, slug, log):
        raise KeyError("x")
    last = _serve(monkeypatch, broken)[-1]
    assert last["kind"] == "error" and last["network"] is False and "KeyError" in last["message"]
