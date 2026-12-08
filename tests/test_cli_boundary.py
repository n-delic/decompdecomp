"""`decomp set-aside` and `decomp boundary`: operator CLI commands talking to the running app."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from decompnet.app import cli, window


@pytest.fixture
def app(tmp_path, monkeypatch):
    home = tmp_path / "home"
    (home / ".decomp").mkdir(parents=True)
    monkeypatch.setenv("DECOMP_HOME", str(home))
    seen = {"requests": [], "jobs": {}}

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
            return self.answer(200, {})

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])) or b"{}")
            seen["requests"].append(("POST", self.path, body, self.headers.get("User-Agent")))
            if self.path in ("/api/setaside", "/api/reopen"):
                return self.answer(200, {"ok": True})
            if self.path == "/api/boundary-repairs":
                if body.get("action") == "preview":
                    return self.answer(200, {
                        "function": body["function"],
                        "action": body["repair"],
                        "start": body.get("entry") or 0x80121DAC,
                        "end": body.get("end") or 0x80121EB0,
                        "old_size": 260,
                        "new_size": 276,
                        "revision": "rev123",
                        "image": "img456",
                    })
                return self.answer(200, {"job": "boundary-apply"})
            return self.answer(404, {"error": "unknown"})

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    (home / ".decomp" / "server.json").write_text(json.dumps({"port": server.server_address[1], "secret": "s3cret", "pid": 1}))
    seen["jobs"]["boundary-apply"] = {
        "state": "done",
        "log": ["Boundary decision saved. Original records and attempt history retained."],
        "result": {"key": "boundary-repair:1:1"},
    }
    yield seen
    server.shutdown()


def posts(app):
    return [(path, body) for method, path, body, _ in app["requests"] if method == "POST"]


def test_set_aside_and_reopen_cli(app, capsys):
    assert cli.main(["set-aside", "a-game", "func_80035C14", "--why", "hand-written asm"]) == 0
    assert posts(app) == [("/api/setaside", {"slug": "a-game", "name": "func_80035C14", "why": "hand-written asm", "library": False})]
    assert all(agent == f"{window.TOKEN_AGENT}s3cret" for *_, agent in app["requests"])
    assert "set aside func_80035C14 in a-game" in capsys.readouterr().out

    assert cli.main(["set-aside", "a-game", "func_80035C14", "--reopen"]) == 0
    assert posts(app)[1] == ("/api/reopen", {"slug": "a-game", "name": "func_80035C14"})
    assert "reopened func_80035C14 in a-game" in capsys.readouterr().out


def test_boundary_dry_run_and_apply_cli(app, capsys):
    assert cli.main(["boundary", "a-game", "func_80121DAC_raw_slot_06", "extend_start", "--start", "0x80121D9C", "--dry-run"]) == 0
    assert len(posts(app)) == 1
    assert posts(app)[0] == ("/api/boundary-repairs", {
        "slug": "a-game",
        "action": "preview",
        "function": "func_80121DAC_raw_slot_06",
        "repair": "extend_start",
        "end": None,
        "entry": 0x80121D9C,
    })
    assert "0x80121D9C..0x80121EB0 (260 -> 276 bytes)" in capsys.readouterr().out

    assert cli.main(["boundary", "a-game", "func_80121DAC_raw_slot_06", "extend_start", "--start", "0x80121D9C", "--note", "include 25.6f load"]) == 0
    assert posts(app)[-1] == ("/api/boundary-repairs", {
        "slug": "a-game",
        "action": "apply",
        "function": "func_80121DAC_raw_slot_06",
        "repair": "extend_start",
        "revision": "rev123",
        "image": "img456",
        "end": None,
        "entry": 0x80121D9C,
        "note": "include 25.6f load",
    })
    assert "Boundary decision saved." in capsys.readouterr().out
