"""`decomp reimport`: a project's game split again by the running app, asked as the window asks (server.json's
secret, as `decomp commit` does), its job followed to the end."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from decompnet.app import cli


@pytest.fixture
def app(tmp_path, monkeypatch):
    home = tmp_path / "home"
    (home / ".decomp").mkdir(parents=True)
    monkeypatch.setenv("DECOMP_HOME", str(home))
    seen = {"requests": [], "state": {"job": None, "available": True, "name": "game.z64"},
            "jobs": {"r1": {"state": "done", "log": ["Starting reimport.", "Reimport complete: 7 functions; 5 still match."],
                            "result": {"slug": "a-game", "functions": 7, "matched": 5}}}}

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
            seen["requests"].append(("GET", self.path, None))
            if self.path.startswith("/api/job?id="):
                return self.answer(200, seen["jobs"][self.path.split("=", 1)[1]])
            return self.answer(200, seen["state"])

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])) or b"{}")
            seen["requests"].append(("POST", self.path, body))
            return self.answer(200, {"job": "r1"})

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    (home / ".decomp" / "server.json").write_text(json.dumps({"port": server.server_address[1], "secret": "s3cret", "pid": 1}))
    yield seen
    server.shutdown()


def posts(app):
    return [(path, body) for method, path, body in app["requests"] if method == "POST"]


def test_reimport_starts_the_saved_original_follows_the_job_and_reports_the_matches(app, capsys):
    assert cli.main(["reimport", "a-game"]) == 0
    assert posts(app) == [("/api/reimport", {"slug": "a-game"})]
    out = capsys.readouterr().out
    assert "Reimport complete: 7 functions; 5 still match." in out
    assert "reimported a-game: 7 functions, 5 matched" in out


def test_reimport_sends_the_game_given_as_a_full_path(app, tmp_path, capsys):
    game = tmp_path / "game.z64"
    assert cli.main(["reimport", "a-game", "--game", str(game)]) == 0
    assert posts(app) == [("/api/reimport", {"slug": "a-game", "path": str(game.resolve())})]


def test_reimport_says_why_the_saved_original_cannot_be_used_and_starts_nothing(app, capsys):
    app["state"] = {"job": None, "available": False, "reason": "The original game is missing from this project folder."}
    assert cli.main(["reimport", "a-game"]) == 1
    assert posts(app) == []
    assert "missing from this project folder" in capsys.readouterr().err


def test_reimport_follows_one_already_running_instead_of_starting_another(app, capsys):
    app["state"] = {"job": "r1", "state": "running"}
    assert cli.main(["reimport", "a-game"]) == 0
    assert posts(app) == []
    assert "already running" in capsys.readouterr().out


def test_a_failed_reimport_says_why_and_exits_nonzero(app, capsys):
    app["jobs"]["r1"] = {"state": "error", "log": ["Starting reimport."], "error": "The original game or its analysis changed."}
    assert cli.main(["reimport", "a-game"]) == 1
    assert "analysis changed" in capsys.readouterr().err


def test_reimport_needs_the_app_running(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("DECOMP_HOME", str(tmp_path / "empty"))
    assert cli.main(["reimport", "a-game"]) == 1
    assert "isn't running" in capsys.readouterr().err
