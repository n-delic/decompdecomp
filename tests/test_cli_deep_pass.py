"""`decomp deep-pass`: the project's deep pass (the Deep Permuter panel's Run deep pass) started, stopped and
followed from the command line, as a scheduled nightly job does (tools/decomp-nightly-deep-pass.sh), by asking the
running app as the window asks (server.json's secret, as `decomp agents` does)."""

from __future__ import annotations

import datetime
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from decompnet.app import cli, window

PROJECTS = [
    {"slug": "done-game", "title": "Done", "functions": 10, "matched": 8, "set_aside": 1, "not_c": 1, "working": 0},
    {"slug": "busy-game", "title": "Busy", "functions": 50, "matched": 10, "working": 2},
    {"slug": "open-game", "title": "Open", "functions": 40, "matched": 10, "set_aside": 5, "working": 0},
    {"slug": "searching", "title": "Searching", "functions": 40, "matched": 1, "working": 0, "deep_permuter": True},
    {"slug": "broken", "title": "Broken", "working": 0, "broken": "can't be read"},
]


@pytest.fixture
def app(tmp_path, monkeypatch):
    home = tmp_path / "home"
    (home / ".decomp").mkdir(parents=True)
    monkeypatch.setenv("DECOMP_HOME", str(home))
    seen = {"requests": [], "state": {"state": "running", "progress": {"phase": "Searching", "done": 3}}}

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
            seen["requests"].append(("GET", self.path, None, self.headers.get("User-Agent")))
            if self.path == "/api/projects":
                return self.answer(200, PROJECTS)
            return self.answer(200, seen["state"])

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])) or b"{}")
            seen["requests"].append(("POST", self.path, body, self.headers.get("User-Agent")))
            if body.get("slug") == "nope":
                return self.answer(400, {"error": "No project called nope."})
            return self.answer(200, {"state": "running"})

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    (home / ".decomp" / "server.json").write_text(json.dumps({"port": server.server_address[1], "secret": "s3cret", "pid": 1}))
    yield seen
    server.shutdown()


def posts(app):
    return [(path, body) for method, path, body, _ in app["requests"] if method == "POST"]


def test_start_asks_for_run_deep_pass_on_the_named_project(app, capsys):
    assert cli.main(["deep-pass", "start", "open-game"]) == 0
    assert posts(app) == [("/api/permuter/pass", {"slug": "open-game", "action": "start", "repeat": False})]
    assert all(agent == f"{window.TOKEN_AGENT}s3cret" for *_, agent in app["requests"])
    assert "started the deep pass on open-game" in capsys.readouterr().out


def test_start_passes_threads_repeat_and_maximum_throughput(app):
    assert cli.main(["deep-pass", "start", "open-game", "--repeat", "--threads", "4", "--maximum-throughput"]) == 0
    assert posts(app) == [("/api/permuter/pass", {"slug": "open-game", "action": "start", "repeat": True,
                                                  "threads": 4, "maximum_throughput": True})]


def test_random_picks_only_projects_with_open_functions_and_no_deep_search(app, capsys):
    assert cli.main(["deep-pass", "start", "--random", "--skip-working"]) == 0
    assert posts(app) == [("/api/permuter/pass", {"slug": "open-game", "action": "start", "repeat": False})]
    assert "picked open-game (Open, 25 open) of 1 projects" in capsys.readouterr().out


def test_candidates_keep_projects_helpers_work_on_unless_asked_to_skip_them():
    assert [p["slug"] for p in cli._deep_pass_candidates(PROJECTS, False)] == ["busy-game", "open-game"]
    assert [p["slug"] for p in cli._deep_pass_candidates(PROJECTS, True)] == ["open-game"]


def test_start_needs_one_project_or_random(app, capsys):
    assert cli.main(["deep-pass", "start"]) == 1
    assert cli.main(["deep-pass", "start", "open-game", "--random"]) == 1
    assert posts(app) == []
    assert "--random" in capsys.readouterr().err


def test_a_refusal_is_the_apps_sentence(app, capsys):
    assert cli.main(["deep-pass", "start", "nope"]) == 1
    assert "No project called nope." in capsys.readouterr().err


def test_until_waits_and_stops_the_pass_at_that_time(app, monkeypatch, capsys):
    clock = {"now": 1_000_000.0}
    monkeypatch.setattr(cli, "_until", lambda text, now=None: clock["now"] + 150)
    monkeypatch.setattr(cli.time, "time", lambda: clock["now"])
    monkeypatch.setattr(cli.time, "sleep", lambda s: clock.__setitem__("now", clock["now"] + s))
    assert cli.main(["deep-pass", "start", "open-game", "--until", "09:00"]) == 0
    assert posts(app) == [("/api/permuter/pass", {"slug": "open-game", "action": "start", "repeat": False}),
                          ("/api/permuter/pass", {"slug": "open-game", "action": "stop"})]
    polls = [path for method, path, *_ in app["requests"] if method == "GET"]
    assert polls == ["/api/permuter/pass?slug=open-game&view=control"] * 3  # at 60, 120 and 150 s; then stop
    assert "stopped the deep pass on open-game at 09:00" in capsys.readouterr().out


def test_until_returns_when_the_pass_ends_by_itself(app, monkeypatch):
    app["state"] = {"state": "done"}
    monkeypatch.setattr(cli.time, "sleep", lambda s: None)
    assert cli.main(["deep-pass", "start", "open-game", "--until", "09:00"]) == 0
    assert [body["action"] for _, body in posts(app)] == ["start"]


def test_until_is_the_next_time_the_clock_reads_it():
    morning = datetime.datetime(2026, 12, 16, 2, 0).timestamp()
    assert datetime.datetime.fromtimestamp(cli._until("09:00", morning)) == datetime.datetime(2026, 12, 16, 9, 0)
    evening = datetime.datetime(2026, 12, 16, 23, 0).timestamp()
    assert datetime.datetime.fromtimestamp(cli._until("09:00", evening)) == datetime.datetime(2026, 12, 17, 9, 0)
    with pytest.raises(SystemExit):
        cli._until("nine", morning)


def test_stop_without_a_project_stops_every_running_deep_search(app, capsys):
    assert cli.main(["deep-pass", "stop"]) == 0
    assert posts(app) == [("/api/permuter/pass", {"slug": "searching", "action": "stop"})]
    assert cli.main(["deep-pass", "stop", "open-game"]) == 0
    assert posts(app)[-1] == ("/api/permuter/pass", {"slug": "open-game", "action": "stop"})


def test_status_says_how_the_pass_goes(app, capsys):
    assert cli.main(["deep-pass", "status", "open-game"]) == 0
    assert "open-game: running (phase Searching, done 3)" in capsys.readouterr().out
    assert cli.main(["deep-pass", "status"]) == 0
    assert "searching: running" in capsys.readouterr().out


def test_status_is_1_when_the_app_isnt_running(tmp_path, monkeypatch):
    monkeypatch.setenv("DECOMP_HOME", str(tmp_path))
    assert cli.main(["deep-pass", "status"]) == 1
