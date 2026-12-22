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
    seen = {"requests": [], "full": 0, "advancing": False, "state": {"state": "running", "progress": {"phase": "Searching", "done": 3}}}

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
            if "view=control" not in self.path:  # the full status: what --next-after reads as progress
                seen["full"] += 1
                return self.answer(200, {"total": 40, "completed": seen["full"] if seen["advancing"] else 3,
                                         "improvements": [{"new_score": 100}]})
            if seen.get("sequence"):  # control states in turn, then seen["state"]
                return self.answer(200, seen["sequence"].pop(0))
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


@pytest.fixture
def clock(monkeypatch):
    now = {"t": 1_000_000.0}
    monkeypatch.setattr(cli, "_until", lambda text, now_=None: now["t"] + 3600)
    monkeypatch.setattr(cli.time, "time", lambda: now["t"])
    monkeypatch.setattr(cli.time, "sleep", lambda s: now.__setitem__("t", now["t"] + s))
    monkeypatch.setattr("random.choice", lambda items: items[-1])  # open-game first, then busy-game
    return now


def actions(app):
    return [(body["slug"], body["action"]) for _, body in posts(app)]


def test_next_after_moves_to_another_project_when_the_pass_stalls(app, clock, capsys):
    assert cli.main(["deep-pass", "start", "--random", "--until", "09:00", "--next-after", "10"]) == 0
    assert actions(app) == [("open-game", "start"), ("open-game", "stop"),
                            ("busy-game", "start"), ("busy-game", "stop")]
    out = capsys.readouterr().out
    assert "stopped the deep pass on open-game: no progress for 10 minutes" in out
    assert "no other project is left to search" in out
    assert clock["t"] < 1_000_000 + 3600  # it left before the deadline: nothing else to search


def test_next_after_stays_while_the_pass_gets_somewhere(app, clock):
    app["advancing"] = True
    assert cli.main(["deep-pass", "start", "--random", "--until", "09:00", "--next-after", "10"]) == 0
    assert actions(app) == [("open-game", "start"), ("open-game", "stop")]


def test_next_after_moves_on_when_the_pass_ends_by_itself(app, clock, capsys):
    app["state"] = {"state": "done"}
    assert cli.main(["deep-pass", "start", "--random", "--until", "09:00", "--next-after", "10"]) == 0
    assert actions(app) == [("open-game", "start"), ("open-game", "stop"), ("busy-game", "start"), ("busy-game", "stop")]
    assert "its pass ended" in capsys.readouterr().out


def test_next_after_moves_on_when_the_pass_fails(app, clock, capsys):
    app["state"] = {"state": "error", "error": "Shared metadata is still being prepared. Try again shortly."}
    assert cli.main(["deep-pass", "start", "--random", "--until", "09:00", "--next-after", "10"]) == 0
    assert actions(app) == [("open-game", "start"), ("open-game", "stop"), ("busy-game", "start"), ("busy-game", "stop")]
    assert "stopped the deep pass on open-game: its pass failed" in capsys.readouterr().out


def test_a_failed_pass_without_next_after_ends_the_run(app, clock):
    app["state"] = {"state": "error", "error": "boom"}
    assert cli.main(["deep-pass", "start", "--random", "--until", "09:00"]) == 1


def test_a_pass_lost_to_an_app_restart_starts_again_on_the_same_project(app, clock, capsys):
    app["sequence"] = [{"state": "running"}, {"state": "idle"}]  # the app restarted: it no longer knows the pass
    assert cli.main(["deep-pass", "start", "--random", "--until", "09:00", "--next-after", "10"]) == 0
    assert actions(app)[:3] == [("open-game", "start"), ("open-game", "start"), ("open-game", "stop")]
    assert "stopped without finishing (the app restarted?): starting it again (1 of 3)" in capsys.readouterr().out


def test_a_pass_that_keeps_vanishing_moves_on_after_the_restarts(app, clock, capsys):
    app["state"] = {"state": "idle"}
    assert cli.main(["deep-pass", "start", "--random", "--until", "09:00", "--next-after", "10"]) == 0
    assert actions(app)[:5] == [("open-game", "start")] * 4 + [("open-game", "stop")]
    assert actions(app)[5] == ("busy-game", "start")
    assert "stopped the deep pass on open-game: its pass ended" in capsys.readouterr().out


def test_a_finished_pass_isnt_started_again(app, clock):
    app["state"] = {"state": "done"}
    assert cli.main(["deep-pass", "start", "open-game", "--until", "09:00"]) == 0
    assert actions(app) == [("open-game", "start")]


def test_next_after_needs_random_and_until(app, capsys):
    assert cli.main(["deep-pass", "start", "open-game", "--until", "09:00", "--next-after", "10"]) == 1
    assert cli.main(["deep-pass", "start", "--random", "--next-after", "10"]) == 1
    assert posts(app) == []


def rotation_of(home):
    return json.loads((home / ".decomp" / cli.DEEP_PASS_ROTATION).read_text())


def test_rotate_skips_projects_that_had_their_turn_across_runs(app, tmp_path, monkeypatch, capsys):
    home = tmp_path / "home"
    monkeypatch.setattr("random.choice", lambda items: items[-1])
    assert cli.main(["deep-pass", "start", "--random", "--rotate"]) == 0  # night one: open-game
    assert cli.main(["deep-pass", "start", "--random", "--rotate"]) == 0  # night two: busy-game, not open-game again
    assert actions(app) == [("open-game", "start"), ("busy-game", "start")]
    assert rotation_of(home) == {"round": 1, "visited": ["open-game", "busy-game"]}
    assert "of 1 projects not yet visited in round 1" in capsys.readouterr().out


def test_rotate_starts_a_new_round_once_every_project_had_its_turn(app, tmp_path, monkeypatch, capsys):
    home = tmp_path / "home"
    (home / ".decomp" / cli.DEEP_PASS_ROTATION).write_text(json.dumps({"round": 3, "visited": ["open-game", "busy-game"]}))
    monkeypatch.setattr("random.choice", lambda items: items[0])
    assert cli.main(["deep-pass", "start", "--random", "--rotate"]) == 0
    assert actions(app) == [("busy-game", "start")]
    assert rotation_of(home) == {"round": 4, "visited": ["busy-game"]}
    assert "every project has had its turn: starting round 4" in capsys.readouterr().out


def test_rotate_with_next_after_moves_through_unvisited_projects(app, clock, tmp_path):
    home = tmp_path / "home"
    (home / ".decomp" / cli.DEEP_PASS_ROTATION).write_text(json.dumps({"round": 1, "visited": ["open-game"]}))
    assert cli.main(["deep-pass", "start", "--random", "--rotate", "--until", "09:00", "--next-after", "10"]) == 0
    # busy-game had no turn yet; then this round is done, and the next one may not revisit tonight's busy-game
    assert actions(app) == [("busy-game", "start"), ("busy-game", "stop"), ("open-game", "start"), ("open-game", "stop")]
    assert rotation_of(home) == {"round": 2, "visited": ["open-game"]}


def test_rotate_needs_random(app):
    assert cli.main(["deep-pass", "start", "open-game", "--rotate"]) == 1
    assert posts(app) == []
