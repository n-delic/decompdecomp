"""`decomp work`: the running app's Background work rows listed and stopped from the command line, as the sidebar's
Background work view does, by asking the app as the window asks (server.json's secret)."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from decompnet.app import cli, window

ITEMS = [
    {"kind": "permuter", "key": "hexen", "project": "hexen", "title": "Background permuter", "state": "running",
     "detail": "func_1", "stoppable": True},
    {"kind": "purpose", "key": "abc", "project": "hexen", "title": "Background permutation", "state": "running",
     "detail": "1 working", "stoppable": True},
    {"kind": "job", "key": "j1", "project": "scooby", "title": "offload", "state": "running",
     "detail": "Searching in the cloud", "stoppable": True},
    {"kind": "rust-lanes", "key": "9:hexen", "project": "hexen", "title": "Rust search process", "state": "running",
     "detail": "a Deep search process", "stoppable": False},
    {"kind": "agent", "key": "166", "project": "hexen", "title": "claude-haiku-1", "state": "working",
     "detail": "reads the permuter's report", "stoppable": True},
    {"kind": "drafter", "key": "hexen", "project": "hexen", "title": "Machine drafts", "state": "running",
     "detail": "8 of 90", "stoppable": True},
]


@pytest.fixture
def app(tmp_path, monkeypatch):
    home = tmp_path / "home"
    (home / ".decomp").mkdir(parents=True)
    monkeypatch.setenv("DECOMP_HOME", str(home))
    seen = {"stopped": [], "agents": []}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def answer(self, code, data):
            raw = json.dumps(data).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            if self.path == "/health":
                return self.answer(200, {"app": "decomp-wtf", "version": __import__("decompnet").__version__})
            seen["agents"].append(self.headers.get("User-Agent"))
            self.answer(200, {"items": ITEMS})

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])) or b"{}")
            if body["key"] == "j1":
                return self.answer(400, {"error": "This job has already finished. Refresh the list."})
            seen["stopped"].append((body["kind"], body["key"]))
            self.answer(200, {"requested": True})

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    (home / ".decomp" / "server.json").write_text(json.dumps(
        {"port": server.server_port, "secret": "s3cret", "pid": __import__("os").getpid()}))
    yield seen
    server.shutdown()


def test_list_filters_and_asks_as_the_window(app, capsys):
    assert cli.main(["work", "list", "--deep"]) == 0
    out = capsys.readouterr().out
    assert "Background permuter" in out and "offload" in out
    assert "Rust search process" not in out
    assert "Machine drafts" not in out
    assert app["agents"][0].endswith("s3cret") and app["agents"][0].startswith(window.TOKEN_AGENT)


def test_stop_deep_stops_only_stoppable_searches_and_goes_on_past_a_finished_one(app, capsys):
    assert cli.main(["work", "stop", "--deep"]) == 0
    assert app["stopped"] == [("permuter", "hexen"), ("purpose", "abc")]  # the finished job's refusal didn't stop the rest
    captured = capsys.readouterr()
    assert "already finished" in captured.err
    assert "Machine drafts" not in captured.out and "claude-haiku" not in captured.out  # an agent is not a search


def test_stop_without_a_filter_stops_nothing(app, capsys):
    assert cli.main(["work", "stop"]) == 1
    assert app["stopped"] == []


def test_dry_run_stops_nothing(app, capsys):
    assert cli.main(["work", "stop", "--project", "hexen", "--dry-run"]) == 0
    assert app["stopped"] == []
    assert capsys.readouterr().out.count("would stop") == 4  # the permuter, the permutation, the agent and the drafter; not the process
