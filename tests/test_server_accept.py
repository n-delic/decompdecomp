"""Client resets and bursts of resets must not close or crash the local HTTP servers."""

import argparse
import asyncio
import json
import logging
import socket
import struct
import sys
import threading
import time
from types import SimpleNamespace

import httpx
import pytest
import uvicorn
from starlette.applications import Starlette
from starlette.responses import PlainTextResponse
from starlette.routing import Route
from starlette.testclient import TestClient

from decompnet.app import cli
from decompnet.app.engine import RomNetwork
from decompnet.app.server import build
from decompnet.app.sessions import Sessions

from .test_app_server import SECRET, WINDOW
from .test_loading import tiny_game

LINGER_RESET = struct.pack("HH" if sys.platform == "win32" else "ii", 1, 0)
BURST_THREADS = 8
BURST_PER_THREAD = 250
OPEN_CONNECTION_FLOOD = 560  # exceeds Windows select()'s ~512-socket ceiling


def _live_app() -> Starlette:
    async def live(request):
        return PlainTextResponse("live")

    async def hold(request):
        await asyncio.sleep(2)
        return PlainTextResponse("held")

    return Starlette(routes=[Route("/live", live), Route("/hold", hold)])


def _reset_once(address: tuple[str, int]) -> None:
    try:
        with socket.create_connection(address, timeout=2) as conn:
            conn.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, LINGER_RESET)
    except OSError:
        pass


def _reset_burst(address: tuple[str, int], threads: int = BURST_THREADS, per_thread: int = BURST_PER_THREAD) -> None:
    def worker() -> None:
        for _ in range(per_thread):
            _reset_once(address)

    workers = [threading.Thread(target=worker) for _ in range(threads)]
    for worker_thread in workers:
        worker_thread.start()
    for worker_thread in workers:
        worker_thread.join()


def _spy_run_server(monkeypatch) -> list[tuple[uvicorn.Server, list[socket.socket] | None]]:
    calls: list[tuple[uvicorn.Server, list[socket.socket] | None]] = []
    real_run_server = cli.run_server

    def spy(server, sockets=None):
        calls.append((server, sockets))
        return real_run_server(server, sockets=sockets)

    monkeypatch.setattr(cli, "run_server", spy)
    return calls


def _make_reset_server(address: tuple[str, int], seen: list[bool]):
    class ResetTestServer(uvicorn.Server):
        async def main_loop(self):
            # startup() already registered the listener; two synchronous connects here queue one live socket and one
            # immediate reset before the event loop pumps the next accept.
            with socket.create_connection(address, timeout=2):
                _reset_once(address)
                async with httpx.AsyncClient(timeout=5, trust_env=False) as client:
                    response = await client.get(f"http://127.0.0.1:{address[1]}/live")
                assert response.status_code == 200
                assert response.text == "live"
            if sys.platform == "win32":
                assert isinstance(asyncio.get_running_loop(), asyncio.SelectorEventLoop)
                assert self.config.backlog == cli.WINDOWS_BACKLOG
                assert self.config.limit_concurrency == cli.WINDOWS_CONCURRENCY
            seen.append(True)
            self.should_exit = True

    return ResetTestServer


def test_server_accepts_connections_after_a_client_reset(monkeypatch):
    app = _live_app()
    seen: list[bool] = []
    with cli._listen(0) as listener:
        address = listener.getsockname()
        monkeypatch.setattr(uvicorn, "Server", _make_reset_server(address, seen))
        server = uvicorn.Server(cli.server_config(app))
        cli.run_server(server, sockets=[listener])
    assert seen == [True]


def test_server_survives_a_burst_of_client_resets():
    """Windows select() caps at 512 sockets; with a bounded backlog, a burst of resets never crashes run_server."""
    app = _live_app()
    config = cli.server_config(app)
    if sys.platform == "win32":
        assert config.backlog == cli.WINDOWS_BACKLOG
        assert config.limit_concurrency == cli.WINDOWS_CONCURRENCY
    server = uvicorn.Server(config)
    errors: list[BaseException] = []

    with cli._listen(0) as listener:
        address = listener.getsockname()

        def serve() -> None:
            try:
                cli.run_server(server, sockets=[listener])
            except BaseException as exc:
                errors.append(exc)

        thread = threading.Thread(target=serve, daemon=True)
        thread.start()
        try:
            for _ in range(100):
                if server.started or not thread.is_alive():
                    break
                time.sleep(0.05)
            assert server.started and thread.is_alive()

            _reset_burst(address)
            assert thread.is_alive() and not errors

            with httpx.Client(timeout=5, trust_env=False) as client:
                response = client.get(f"http://127.0.0.1:{address[1]}/live")
            assert response.status_code == 200 and response.text == "live"
        finally:
            server.should_exit = True
            thread.join(timeout=10)
    assert not errors


@pytest.mark.skipif(sys.platform != "win32", reason="Windows select() ~512-socket limit")
def test_server_stays_alive_when_open_connections_exceed_select_limit():
    """Windows `server_config` caps active HTTP connections so >512 concurrent requests cannot overflow select()."""
    app = _live_app()
    config = cli.server_config(app, timeout_graceful_shutdown=0.1)
    assert config.limit_concurrency == cli.WINDOWS_CONCURRENCY
    server = uvicorn.Server(config)
    errors: list[BaseException] = []
    held: list[socket.socket] = []

    with cli._listen(0) as listener:
        address = listener.getsockname()

        def serve() -> None:
            try:
                cli.run_server(server, sockets=[listener])
            except BaseException as exc:
                errors.append(exc)

        thread = threading.Thread(target=serve, daemon=True)
        thread.start()
        try:
            for _ in range(100):
                if server.started or not thread.is_alive():
                    break
                time.sleep(0.05)
            assert server.started and thread.is_alive()

            for _ in range(OPEN_CONNECTION_FLOOD):
                conn = socket.create_connection(address, timeout=2)
                conn.sendall(b"GET /hold HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n")
                held.append(conn)
            time.sleep(0.2)
            assert thread.is_alive() and not errors

            with httpx.Client(timeout=5, trust_env=False) as client:
                response = client.get(f"http://127.0.0.1:{address[1]}/live")
            assert response.status_code in (200, 503)
        finally:
            for conn in held:
                try:
                    conn.close()
                except OSError:
                    pass
            server.should_exit = True
            thread.join(timeout=10)
    assert not errors


def test_cli_run_and_serve_route_through_run_server(monkeypatch, tmp_path):
    """Both windowed `cli.run` and headless `cli._serve` must go through `server_config` and `run_server`."""
    app = _live_app()
    real_listen = cli._listen

    # Windowed mode: cli.run
    with real_listen(0) as listener:
        address = listener.getsockname()
        seen: list[bool] = []
        quit_calls: list[bool] = []
        home = tmp_path / "run-home"
        mcp = SimpleNamespace(streamable_http_app=lambda **kwargs: app)

        monkeypatch.setattr(cli, "home_dir", lambda: home)
        monkeypatch.setattr(cli, "use_own_wine_prefix", lambda: None)
        monkeypatch.setattr("decompnet.app.support.file_log", lambda path: logging.getLogger("decompdecomp"))
        monkeypatch.setattr(cli, "replace_older", lambda state_file: None)
        monkeypatch.setattr(cli.window, "wanted", lambda: False)
        monkeypatch.setattr(cli, "_listen", lambda port, exact=False: listener)
        monkeypatch.setattr("decompnet.app.cleanup.old_registrations", lambda internal: None)
        monkeypatch.setattr("decompnet.app.engine.RomNetwork", lambda db, root: object())
        monkeypatch.setattr("decompnet.app.server.build",
                            lambda net, internal, port, secret, **kwargs: (
                                mcp, None, None, lambda: quit_calls.append(True)))
        monkeypatch.setattr(cli.tray, "start", lambda open_app, quit_app: False)
        monkeypatch.setattr(cli, "_open_when_ready", lambda port: None)
        monkeypatch.setattr(uvicorn, "Server", _make_reset_server(address, seen))
        run_calls = _spy_run_server(monkeypatch)

        assert cli.run(argparse.Namespace(port=0)) == 0
        assert len(run_calls) == 1 and run_calls[0][1] == [listener]
        assert seen == [True] and quit_calls == [True]

    # Headless mode: cli._serve
    with real_listen(0) as listener:
        address = listener.getsockname()
        seen = []
        stopped = threading.Event()
        monkeypatch.setattr("signal.signal", lambda *how: None)
        monkeypatch.setattr("decompnet.app.tui.run", lambda *args, **kwargs: None)
        monkeypatch.setattr(uvicorn, "Server", _make_reset_server(address, seen))
        run_calls = _spy_run_server(monkeypatch)

        cli._serve(app, listener, address[1], "secret", tmp_path, Sessions(), None, stopped.set,
                   wait=lambda: stopped.wait(10))
        assert len(run_calls) == 1 and run_calls[0][1] == [listener]
        assert stopped.is_set() and seen == [True]


def test_room_server_accepts_connections_after_resets(monkeypatch, tmp_path):
    """Shared rooms (`routes/rooms.py`) use `server_config` and `run_server` so client resets never kill the room."""
    home = tmp_path / "room-home"
    (home / ".decomp").mkdir(parents=True)
    net = RomNetwork(home / ".decomp" / "decomp.db", home)
    tiny_game(net, "room-reset")
    cfg = json.loads(net.project_row("room-reset")["config"])
    cfg["rom"].update(title="Demo", game_code="DEMO", region="US", sha1="0" * 40)
    with net.store.tx() as db:
        db.execute("UPDATE projects SET config=? WHERE slug=?", (json.dumps(cfg), "room-reset"))

    run_calls = _spy_run_server(monkeypatch)

    with cli._listen(0) as free:
        room_port = free.getsockname()[1]
    port = 6498
    mcp, _, security, _ = build(net, home / ".decomp", port, SECRET)
    client = TestClient(mcp.streamable_http_app(transport_security=security, host="127.0.0.1"),
                        base_url=f"http://127.0.0.1:{port}", headers=WINDOW)
    try:
        job = client.post("/api/collab/start", headers={"X-Decomp": "1"}, json={
            "slug": "room-reset", "mode": "address",
            "address": f"http://127.0.0.1:{room_port}", "port": room_port,
        })
        assert job.status_code == 200, job.text
        jid = job.json()["job"]
        for _ in range(100):
            state = client.get("/api/job", params={"id": jid}).json()
            if state["state"] != "running":
                break
            time.sleep(0.05)
        assert state["state"] == "done", state
        invite = state["result"]["link"].split("/join/")[1].split("#")[0]
        assert len(run_calls) == 1
        if sys.platform == "win32":
            assert run_calls[0][0].config.backlog == cli.WINDOWS_BACKLOG
            assert run_calls[0][0].config.limit_concurrency == cli.WINDOWS_CONCURRENCY

        _reset_once(("127.0.0.1", room_port))
        _reset_burst(("127.0.0.1", room_port), threads=4, per_thread=100)

        with httpx.Client(timeout=5, trust_env=False) as room_client:
            hello = room_client.get(f"http://127.0.0.1:{room_port}/collab/hello",
                                    params={"room": "room-reset", "invite": invite})
        assert hello.status_code == 200, hello.text
        assert hello.json()["room"] == "room-reset"
    finally:
        client.post("/api/collab/stop", headers={"X-Decomp": "1"}, json={"slug": "room-reset"})
        for server, _ in run_calls:
            server.should_exit = True


def test_room_server_logs_crash_and_drops_dead_entry(monkeypatch, tmp_path, caplog):
    """When a room server thread crashes, the error is logged and `share['servers']` drops the dead port."""
    home = tmp_path / "room-crash-home"
    (home / ".decomp").mkdir(parents=True)
    net = RomNetwork(home / ".decomp" / "decomp.db", home)
    tiny_game(net, "room-crash")
    cfg = json.loads(net.project_row("room-crash")["config"])
    cfg["rom"].update(title="Demo", game_code="DEMO", region="US", sha1="0" * 40)
    with net.store.tx() as db:
        db.execute("UPDATE projects SET config=? WHERE slug=?", (json.dumps(cfg), "room-crash"))

    started_servers: list[uvicorn.Server] = []
    crash_now = threading.Event()
    crashed = threading.Event()
    real_run_server = cli.run_server

    def flaky_run_server(server, sockets=None):
        started_servers.append(server)
        if len(started_servers) == 1:
            server.started = True
            crash_now.wait(5)
            try:
                raise ValueError("too many file descriptors in select()")
            finally:
                crashed.set()
        return real_run_server(server, sockets=sockets)

    monkeypatch.setattr(cli, "run_server", flaky_run_server)

    with cli._listen(0) as free:
        room_port = free.getsockname()[1]
    port = 6499
    mcp, _, security, _ = build(net, home / ".decomp", port, SECRET)
    client = TestClient(mcp.streamable_http_app(transport_security=security, host="127.0.0.1"),
                        base_url=f"http://127.0.0.1:{port}", headers=WINDOW)

    def start_room() -> dict:
        job = client.post("/api/collab/start", headers={"X-Decomp": "1"}, json={
            "slug": "room-crash", "mode": "address",
            "address": f"http://127.0.0.1:{room_port}", "port": room_port,
        })
        assert job.status_code == 200, job.text
        jid = job.json()["job"]
        for _ in range(100):
            state = client.get("/api/job", params={"id": jid}).json()
            if state["state"] != "running":
                break
            time.sleep(0.05)
        assert state["state"] == "done", state
        return state

    try:
        with caplog.at_level(logging.ERROR, logger="decompdecomp"):
            start_room()
            assert len(started_servers) == 1

            crash_now.set()
            assert crashed.wait(5)
            for _ in range(50):
                if "too many file descriptors in select()" in caplog.text:
                    break
                time.sleep(0.02)
            assert "the room server stopped" in caplog.text
            assert "too many file descriptors in select()" in caplog.text

            # Because the crashed thread removed its dead entry in finally, starting again opens a fresh server.
            client.post("/api/collab/stop", headers={"X-Decomp": "1"}, json={"slug": "room-crash"})
            restarted = start_room()
            invite = restarted["result"]["link"].split("/join/")[1].split("#")[0]
            assert len(started_servers) == 2

            with httpx.Client(timeout=5, trust_env=False) as room_client:
                hello = room_client.get(f"http://127.0.0.1:{room_port}/collab/hello",
                                        params={"room": "room-crash", "invite": invite})
            assert hello.status_code == 200, hello.text
            assert hello.json()["room"] == "room-crash"
    finally:
        crash_now.set()
        client.post("/api/collab/stop", headers={"X-Decomp": "1"}, json={"slug": "room-crash"})
        for server in started_servers:
            server.should_exit = True
