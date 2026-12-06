"""A real `decomp serve` in a subprocess of its own home, with no DISPLAY: it starts, signs a browser in by its
one-time link (web_login.new_code), and stops gracefully however it's asked to (`decomp stop`, SIGTERM, SIGHUP,
Windows' Ctrl-Break), exiting 0 through quit_app. From upstream's tests/test_serve.py (n-delic/decompdecomp#322,
hardened in #339), adapted to our sign-in."""

import json
import os
import queue
import signal
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import httpx
import pytest

from decompnet.app import window


class Serve:
    """A real `decomp serve` in a subprocess of its own home, with no DISPLAY and no WAYLAND_DISPLAY, printing what
    it prints; the way it runs on a server, read here like a user would."""

    def __init__(self, home: Path, own_group: bool = False):
        home.mkdir(parents=True, exist_ok=True)
        free = socket.socket()
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
        free.close()
        (home.parent / "user").mkdir(exist_ok=True)  # a scratch HOME: the agent CLIs it finds never see the user's
        env = dict(os.environ, DECOMP_HOME=str(home), DECOMP_PORT=str(port), HOME=str(home.parent / "user"),
                   DECOMP_TRAY="0")
        env.pop("DECOMP_WINDOW", None)  # (the tests' "no window" would skip the desktop check serve must skip itself)
        env.pop("DISPLAY", None)
        env.pop("WAYLAND_DISPLAY", None)
        argv = [sys.executable, "-m", "decompnet.app.cli", "serve", "--port", str(port)]
        self.asked = port
        self.lines: list[str] = []
        # own_group (Windows): a process group of its own, so a Ctrl-Break sent to it reaches it and not pytest
        group = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if own_group and os.name == "nt" else {}
        self.proc = subprocess.Popen(argv, env=env,
                                     stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, **group)
        threading.Thread(target=self._read, daemon=True).start()
        for _ in range(300):  # it answers /health once the server runs (the port it took is in server.json)
            try:
                info = json.loads((home / ".decomp" / "server.json").read_text(encoding="utf-8"))
                with httpx.Client(base_url=f"http://127.0.0.1:{info['port']}") as asking:
                    if asking.get("/health").json().get("app") == "decomp-wtf":
                        self.port, self.secret = int(info["port"]), str(info["secret"])
                        return
            except (OSError, ValueError, KeyError, httpx.HTTPError):  # not up yet, or its old file's port
                pass
            time.sleep(0.1)
        self.stop()
        raise AssertionError("decomp serve didn't start:\n" + "\n".join(self.lines))

    def _read(self) -> None:
        for line in self.proc.stdout:
            self.lines.append(line.rstrip())

    def link(self) -> str:
        """The one-time link it printed (`decomp serve` run again shows a fresh one; here the first is enough)."""
        for _ in range(100):
            for line in self.lines:
                if "/pair?code=" in line:
                    return line.split()[-1]
            time.sleep(0.1)
        raise AssertionError("decomp serve printed no link:\n" + "\n".join(self.lines))

    def stop(self) -> list[str]:
        try:
            self.proc.wait(timeout=0.1)
        except subprocess.TimeoutExpired:
            pass
        else:
            return self.lines
        ask = httpx.Client(base_url=f"http://127.0.0.1:{self.port}")
        try:  # it may have ended on its own between the check above and this ask
            ask.post("/api/quit", json={}, headers={"User-Agent": f"{window.TOKEN_AGENT}{self.secret}", "X-Decomp": "1"})
        except httpx.HTTPError:
            pass
        try:
            self.proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait(timeout=10)
        return self.lines



def test_serve_starts_with_no_display_and_signs_a_browser_in(tmp_path):
    serve = Serve(tmp_path / "home")
    try:
        link = serve.link()
        assert link.startswith(f"http://127.0.0.1:{serve.port}/pair?code=")
        browser = httpx.Client(base_url=f"http://127.0.0.1:{serve.port}", follow_redirects=True)
        signed_in = browser.get(link)  # the link is traded for a cookie, and the browser lands on the GUI
        assert signed_in.status_code == 200 and "<html" in signed_in.text.lower()
        assert browser.get("/api/projects").status_code == 200
        again = httpx.Client(base_url=f"http://127.0.0.1:{serve.port}")
        assert again.get(link).status_code == 401  # spent: a second browser can't reuse it
        browser.close()
        again.close()
    finally:
        serve.stop()


def test_decomp_stop_ends_serve_as_quit_does(tmp_path):
    """`decomp stop` in another shell, the way to stop `decomp serve` from outside on every system (Windows has no
    `kill` a console program can catch), ends it as Quit does: it says so, and the app exits 0."""
    home = tmp_path / "home"
    serve = Serve(home)
    try:
        env = dict(os.environ, DECOMP_HOME=str(home), HOME=str(tmp_path / "user"))
        stopped = subprocess.run([sys.executable, "-m", "decompnet.app.cli", "stop"], env=env, capture_output=True,
                                 text=True, timeout=60)
        assert stopped.returncode == 0 and "stopped" in stopped.stdout, stopped.stdout + stopped.stderr
        assert serve.proc.wait(timeout=30) == 0
    finally:
        serve.stop()


@pytest.mark.skipif(os.name == "nt", reason="a signal to a process: POSIX")
@pytest.mark.parametrize("signame", ["SIGTERM", "SIGHUP"])
def test_a_signal_stops_serve_as_quit_does(tmp_path, signame):
    """`kill` (SIGTERM) or the terminal going away (SIGHUP) ends `decomp serve` through quit_app, which stops the
    helpers, saves progress and exits 0. SIGHUP used to end it where it stood, and SIGTERM too: uvicorn raised it
    again once the server was down, with the default handler."""
    serve = Serve(tmp_path / "home")
    try:
        serve.link()  # (printed once its handlers are in place)
        serve.proc.send_signal(getattr(signal, signame))
        assert serve.proc.wait(timeout=30) == 0, "\n".join(serve.lines)  # not -15 or -1: death by the signal
    finally:
        serve.stop()


@pytest.mark.skipif(os.name != "nt", reason="Ctrl-Break: Windows")
def test_ctrl_break_stops_serve_as_quit_does(tmp_path):
    """Windows' Ctrl-Break (SIGBREAK) ends `decomp serve` through quit_app too, and exits 0: not 0xC000013A, which is
    a process Ctrl-Break ended where it stood. (The signal test above can't send it: it's POSIX only.)"""
    serve = Serve(tmp_path / "home", own_group=True)
    try:
        serve.link()  # (printed once its handlers are in place)
        try:
            serve.proc.send_signal(signal.CTRL_BREAK_EVENT)
        except OSError as e:  # no console to send it through (pytest from an IDE): the environment, not the app
            pytest.skip(f"no console to send Ctrl-Break through: {e}")
        assert serve.proc.wait(timeout=30) == 0, "\n".join(serve.lines)
    finally:
        serve.stop()


HANGS = """
import asyncio, signal, socket
import uvicorn
from decompnet.app import cli

async def app(scope, receive, send):
    if scope["type"] == "lifespan":
        while (await receive())["type"] != "lifespan.shutdown":
            await send({"type": "lifespan.startup.complete"})
        await send({"type": "lifespan.shutdown.complete"})
        return
    print("asked", flush=True)
    await asyncio.sleep(600)  # a request that doesn't end: a helper's open MCP stream, say

sock = socket.socket()
sock.bind(("127.0.0.1", 0))
sock.listen()
server = uvicorn.Server(cli.server_config(app))
signal.signal(signal.SIGTERM, lambda signum, frame: setattr(server, "should_exit", True))  # the server stops
print(sock.getsockname()[1], flush=True)
server.run(sockets=[sock])
print("stopped", flush=True)
"""


@pytest.mark.skipif(os.name == "nt", reason="a signal to a process: POSIX")
def test_a_signal_doesnt_wait_for_a_request_that_never_ends():
    """A stopped server gives requests still running SHUTDOWN_GRACE_SECONDS, then ends them: with no limit, one that
    never ended kept the app up for good. The web server as the app sets it up (server_config), stopped by a signal,
    before an app that hangs. (`decomp serve` doesn't wait at all: a signal there goes to quit_app, _serve.)"""
    from decompnet.app import cli

    proc = subprocess.Popen([sys.executable, "-c", HANGS], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    lines: queue.Queue[str | None] = queue.Queue()
    seen: list[str] = []

    def read() -> None:
        for line in proc.stdout:
            lines.put(line.strip())
        lines.put(None)  # it ended

    def until(wanted) -> str:
        """What it prints, up to the first line `wanted` takes. A thread reads, and this waits 30 s at most: a child
        that never prints that line fails the test instead of hanging the suite."""
        end = time.monotonic() + 30
        while (left := end - time.monotonic()) > 0:
            try:
                line = lines.get(timeout=left)
            except queue.Empty:
                break
            if line is None:
                break
            seen.append(line)
            if wanted(line):
                return line
        raise AssertionError("\n".join(seen) or "it printed nothing")

    threading.Thread(target=read, daemon=True).start()
    hanging = None
    try:
        port = int(until(str.isdigit))
        hanging = socket.create_connection(("127.0.0.1", port))
        hanging.sendall(b"GET / HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n")
        until(lambda line: line == "asked")  # the request is in the app now
        asked = time.monotonic()
        proc.send_signal(signal.SIGTERM)
        until(lambda line: line == "stopped")
        assert time.monotonic() - asked < cli.server_config(None).timeout_graceful_shutdown + 10, "\n".join(seen)
    finally:
        if hanging is not None:
            hanging.close()
        if proc.poll() is None:  # as Serve.stop does: killed and reaped, not left to GC
            proc.kill()
            proc.wait(timeout=10)
