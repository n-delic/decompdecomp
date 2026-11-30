"""`decomp commit` and `decomp push`: a project's save repository committed and pushed by the running app, asked as
the window asks (server.json's secret, as `decomp agents` does), its jobs followed to the end."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from decompnet.app import cli, window

STATUS = {"slug": "a-game", "root": "/saves/a-game", "origin": True, "checkpoint": True}


@pytest.fixture
def app(tmp_path, monkeypatch):
    home = tmp_path / "home"
    (home / ".decomp").mkdir(parents=True)
    monkeypatch.setenv("DECOMP_HOME", str(home))
    seen = {"requests": [], "jobs": {}, "status": dict(STATUS)}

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
            if self.path.startswith("/api/job?id="):
                return self.answer(200, seen["jobs"][self.path.split("=", 1)[1]])
            return self.answer(200, seen["status"])

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])) or b"{}")
            seen["requests"].append(("POST", self.path, body, self.headers.get("User-Agent")))
            if self.path == "/api/repository-auto-commit":
                return self.answer(200, {"enabled": body["enabled"], "awaiting_checkout": not body["folder"],
                                         "pending": 291})
            if body.get("action") == "pull":
                return self.answer(200, {"job": "pull" if body.get("review") else "pull-check"})
            return self.answer(200, {"job": {"/api/repository-setup": "commit", "/api/repository-push": "push",
                                             "/api/repository-sync": "sync"}[self.path]})

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    (home / ".decomp" / "server.json").write_text(json.dumps({"port": server.server_address[1], "secret": "s3cret", "pid": 1}))
    seen["jobs"]["commit"] = {"state": "done", "log": ["Saved progress commit 0123456789ab. Nothing was pushed."],
                              "result": seen["status"]}
    seen["jobs"]["push"] = {"state": "done", "log": ["Pushed 3 commits."],
                            "result": {"status": {"destination": "origin/main"}}}
    seen["jobs"]["sync"] = {"state": "done", "log": ["Checking func_80001000…"],
                            "result": {"folder": "/repos/a-game", "accepted": ["f", "g"], "skipped": [{"function": "h"}],
                                       "committed": "abcdef0123456789"}}
    seen["jobs"]["pull-check"] = {"state": "done", "log": ["origin/main has 5 commits to pull."],
                                  "result": {"pull_review": {"token": "reviewed", "count": 5, "merge": True}}}
    seen["jobs"]["pull"] = {"state": "done", "log": ["Merged 5 commits from origin/main."], "result": {"pull_review": None}}
    yield seen
    server.shutdown()


def posts(app):
    return [(path, body) for method, path, body, _ in app["requests"] if method == "POST"]


def test_commit_asks_for_the_commit_buttons_checkpoint_and_prints_its_log(app, capsys):
    assert cli.main(["commit", "a-game"]) == 0
    assert posts(app) == [("/api/repository-setup", {"slug": "a-game", "action": "checkpoint", "origin": ""})]
    assert all(agent == f"{window.TOKEN_AGENT}s3cret" for *_, agent in app["requests"])
    assert "Saved progress commit 0123456789ab" in capsys.readouterr().out


def test_commit_then_push_pushes_the_repository_the_commit_reported(app, capsys):
    assert cli.main(["commit", "a-game", "--push"]) == 0
    assert posts(app)[1] == ("/api/repository-push", {"slug": "a-game", "folder": "/saves/a-game"})
    out = capsys.readouterr().out
    assert "Pushed 3 commits." in out and "pushed to origin/main" in out


def test_push_alone_reads_the_repository_first(app, capsys):
    assert cli.main(["push", "a-game"]) == 0
    assert app["requests"][0][:2] == ("GET", "/api/repository-setup?slug=a-game")
    assert posts(app) == [("/api/repository-push", {"slug": "a-game", "folder": "/saves/a-game"})]


def test_a_failed_commit_says_why_and_pushes_nothing(app, capsys):
    app["jobs"]["commit"] = {"state": "error", "log": [], "error": "Set Git user.name and user.email before committing."}
    assert cli.main(["commit", "a-game", "--push"]) == 1
    assert "Commit failed: Set Git user.name" in capsys.readouterr().err
    assert [path for path, _ in posts(app)] == ["/api/repository-setup"]


def test_push_without_an_origin_says_where_to_add_one(app, capsys):
    app["status"]["origin"] = False
    assert cli.main(["push", "a-game"]) == 1
    assert "no origin to push to" in capsys.readouterr().err
    assert posts(app) == []


def test_says_when_no_app_runs(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("DECOMP_HOME", str(tmp_path))
    assert cli.main(["commit", "a-game"]) == 1
    assert "isn't running" in capsys.readouterr().err


def test_sync_runs_the_automatic_build_sync_and_reports_its_commit(app, capsys):
    assert cli.main(["sync", "a-game"]) == 0
    assert posts(app) == [("/api/repository-sync", {"slug": "a-game", "folder": "", "automatic": True})]
    out = capsys.readouterr().out
    assert "Checking func_80001000" in out and "2 match(es) added to the build, 1 skipped; committed abcdef012345" in out


def test_sync_then_push_pushes_the_checkout_it_synced(app, capsys):
    assert cli.main(["sync", "a-game", "--folder", "/repos/a-game", "--push"]) == 0
    assert posts(app) == [("/api/repository-sync", {"slug": "a-game", "folder": "/repos/a-game", "automatic": True}),
                          ("/api/repository-push", {"slug": "a-game", "folder": "/repos/a-game"})]
    assert "pushed to origin/main" in capsys.readouterr().out


def test_a_failed_sync_says_why_and_pushes_nothing(app, capsys):
    app["jobs"]["sync"] = {"state": "error", "log": [], "error": "Commit or move the checkout’s existing changes."}
    assert cli.main(["sync", "a-game", "--push"]) == 1
    assert "Sync failed: Commit or move" in capsys.readouterr().err
    assert [path for path, _ in posts(app)] == ["/api/repository-sync"]


def test_auto_commit_binds_the_checkout_given(app, tmp_path, capsys):
    assert cli.main(["auto-commit", "a-game", "--folder", str(tmp_path)]) == 0
    assert posts(app) == [("/api/repository-auto-commit", {"slug": "a-game", "enabled": True,
                                                           "folder": str(tmp_path.resolve())})]
    assert "on for a-game: 291 waiting to commit" in capsys.readouterr().out
    assert cli.main(["auto-commit", "a-game", "--off"]) == 0
    assert posts(app)[-1][1]["enabled"] is False and "off for a-game" in capsys.readouterr().out


PULL = {"slug": "a-game", "folder": "/saves/a-game", "action": "pull"}


def test_pull_only_says_what_it_would_pull(app, capsys):
    assert cli.main(["pull", "a-game"]) == 0
    assert posts(app) == [("/api/repository-push", PULL)]
    out = capsys.readouterr().out
    assert "5 commits to pull" in out and "nothing was pulled: run `decomp pull a-game --yes` to merge" in out


def test_pull_yes_confirms_exactly_what_was_checked(app, capsys):
    assert cli.main(["pull", "a-game", "--yes"]) == 0
    assert posts(app) == [("/api/repository-push", PULL), ("/api/repository-push", {**PULL, "review": "reviewed"})]
    assert "Merged 5 commits" in capsys.readouterr().out


def test_pull_with_nothing_incoming_asks_for_nothing_more(app, capsys):
    app["jobs"]["pull-check"] = {"state": "done", "log": ["No incoming commits."], "result": {"pull_review": None}}
    assert cli.main(["pull", "a-game", "--yes"]) == 0
    assert posts(app) == [("/api/repository-push", PULL)] and "nothing was pulled" not in capsys.readouterr().out


def test_a_pull_that_needs_review_says_why(app, capsys):
    app["jobs"]["pull"] = {"state": "error", "log": [], "error": "Some changes need manual review before merging."}
    assert cli.main(["pull", "a-game", "--yes"]) == 1
    assert "Pull failed: Some changes need manual review" in capsys.readouterr().err
