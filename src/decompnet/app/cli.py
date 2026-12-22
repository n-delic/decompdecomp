"""`decomp`: open decompdecomp in its window (starting the app, or bringing the running one's window to the front).

That's the one way to run it on a desktop. The other commands act on the app: `decomp stop`, `decomp update`,
`decomp setup` (the free compilers and tools), `decomp shortcut` (the apps menu entry). `decomp serve` is the app
itself with no window, for a machine without a desktop (a server in a colo): everything runs, and the GUI is paired
to a browser through an SSH tunnel (sessions.py). A development copy (run from a git checkout) is a separate app
with its own home, port and wine prefix, and never touches the installed one (edition.py).
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import socket
import sys
import threading
import time
import traceback
import urllib.error
import urllib.request
from pathlib import Path

from .. import hostenv
from . import edition, sessions, tray, window

PORTS_TO_TRY = 50
OLD_COOKIE = "decomp_live"  # 1.0.2 and older took the secret in this cookie
HEALTH_TIMEOUT_SECONDS = 1.5
QUIT_WAIT_SECONDS = 10
QUIT_POLL_SECONDS = 0.1
SHUTDOWN_GRACE_SECONDS = 3  # a signal's stop gives requests still running this long, then ends them (server_config)
READY_WAIT_SECONDS = 20
READY_POLL_SECONDS = 0.2
REQUEST_BODY_LIMIT = 80 * 1024 * 1024  # a game file sent by the GUI's import
WINDOWS_BACKLOG = 64  # Windows select() caps at 512 sockets; SelectorEventLoop accepts up to backlog + 1 per tick on Python 3.13+ (3.12 uses backlog) (#348)
WINDOWS_CONCURRENCY = 256  # caps connections with requests in progress below Windows select()'s ~512-socket limit (#361)


def home_dir() -> Path:
    return edition.home_dir()


def use_own_wine_prefix() -> None:
    """Give a development copy a wine prefix of its own. Both copies share the toolchains folder, so without this
    they would share its `.wine`, and quitting one would run `wineserver -k` in the other's prefix, killing the
    compiles it was running. A release keeps the prefix existing installs have; an explicit
    $DECOMPNET_WINE_PREFIX (tests, a scratch home) stays."""
    if edition.DEV and not os.environ.get("DECOMPNET_WINE_PREFIX"):
        from .. import toolchains

        os.environ["DECOMPNET_WINE_PREFIX"] = str(toolchains.root() / ".wine-dev")


def _alive(port: int) -> bool:
    return _running_version(port) is not None


def _running_version(port: int) -> str | None:
    """The version of the decompdecomp answering on this port ("" when it doesn't say), or None."""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=HEALTH_TIMEOUT_SECONDS) as r:
            data = json.loads(r.read())
            return str(data.get("version") or "") if data.get("app") == "decomp-wtf" else None
    except (OSError, ValueError):
        return None


def _version_key(v: str) -> tuple[int, ...]:
    from .updates import version_key  # one rule for which version is newer (pre-releases come before their release)
    return version_key(v)


def _call(info: dict, path: str, body: dict | None = None, timeout: float = 10) -> dict:
    """Call the running app's API as `decomp` itself: its user agent carries the secret from server.json (the
    user's own file, 0600), like the window's (window.token_of). The cookie carries it too, for a running 1.0.2 or
    older, which knew only that: without it, `decomp stop` and the installer couldn't stop the old app."""
    port = info["port"]
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", method="POST" if body is not None else "GET",
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"User-Agent": f"{window.TOKEN_AGENT}{info['secret']}", "X-Decomp": "1",
                                          "Cookie": f"{OLD_COOKIE}={info['secret']}",
                                          "Host": f"127.0.0.1:{port}", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read() or b"{}")


def _state(state_file: Path) -> dict | None:
    """The running app of this home, from its server.json: {port, secret, pid}, or None when none answers."""
    try:
        info = json.loads(state_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return info if isinstance(info, dict) and _alive(info.get("port") or 0) else None


def replace_older(state_file: Path, log=print) -> dict | None:
    """The running app's {port, secret} when it's this version or newer. An older one (still running after an
    upgrade) is stopped, so the new version starts in its place: returns None then, and when nothing runs. One
    instance is one per home: a development copy (~/Decomp-dev) never meets the installed app (~/Decomp)."""
    prev = _state(state_file)
    if prev is None:
        return None
    running = _running_version(prev["port"]) or ""
    mine = __import__("decompnet").__version__
    if running == mine or _version_key(running) > _version_key(mine):
        return prev
    log(f"decompdecomp {running} is still running; restarting it as {mine}")
    try:
        _call(prev, "/api/quit", {})
    except OSError:
        pass
    for _ in range(int(QUIT_WAIT_SECONDS / QUIT_POLL_SECONDS)):
        if not _alive(prev["port"]):
            break
        time.sleep(QUIT_POLL_SECONDS)
    return None


def _listen(start: int, exact: bool = False) -> socket.socket:
    """A listening socket on 127.0.0.1, on the first free port from `start`, kept open and handed to the server: two
    instances starting at the same moment can't both pick the same port. `exact`: that port or nothing (a restart
    into an update keeps its port)."""
    for port in range(start, start + (1 if exact else PORTS_TO_TRY)):
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)  # the last run's connections linger in TIME_WAIT
        for _attempt in range(PORTS_TO_TRY if exact else 1):
            try:
                sock.bind(("127.0.0.1", port))
                sock.listen(128)  # asyncio resets this to config.backlog when serving starts
                return sock
            except OSError:
                time.sleep(READY_POLL_SECONDS if exact else 0)
        sock.close()
    raise SystemExit(f"port {start} is taken" if exact else "no free port for decompdecomp")


def _restart_state() -> dict | None:
    """Set by updates.restart: this process just became the new version and keeps the old one's port and secret."""
    raw = os.environ.pop("DECOMP_RESTART", "")
    try:
        data = json.loads(raw) if raw else None
        return data if isinstance(data, dict) and data.get("port") and data.get("secret") else None
    except ValueError:
        return None


def _open_when_ready(port: int) -> None:
    def wait():
        for _ in range(int(READY_WAIT_SECONDS / READY_POLL_SECONDS)):
            if _alive(port):
                window.open_app()
                return
            time.sleep(READY_POLL_SECONDS)
    threading.Thread(target=wait, daemon=True, name="open-window").start()


def run(args, serve: bool = False) -> int:
    import uvicorn

    from . import cleanup
    from .engine import RomNetwork
    from .server import build
    from .support import file_log

    use_own_wine_prefix()
    home = home_dir()
    internal = home / ".decomp"
    internal.mkdir(parents=True, exist_ok=True)
    log = file_log(internal / "logs" / "decomp.log")  # from the first line on: whatever stops the app is in it
    log.info("%s %s starting (%s)", edition.NAME, __import__("decompnet").__version__, sys.executable)
    if sys.platform == "win32" and not os.environ.get("DECOMP_HOME"):  # a test or experiment leaves the user's alone
        from .launcher import update_windows_command
        try:
            if updated := update_windows_command():
                log.info("updated the old decomp command: %s", updated)
        except OSError:
            log.exception("couldn't update the old decomp command")
    state_file = internal / "server.json"
    restarted = _restart_state()
    prev = None if restarted else replace_older(state_file)
    if prev and serve:  # one app per home: `decomp serve` again shows a fresh link to the running one
        try:
            code, why = _call(prev, "/api/pair", {}).get("code"), "it gave no code"
        except urllib.error.HTTPError as e:  # (404: the app with its own window, which has no sessions)
            code, why = None, "window" if e.code == 404 else f"it answered {e.code} {e.reason}"
        except (OSError, ValueError) as e:
            code, why = None, f"it didn't answer ({e})"
        if code:
            print(f"{edition.NAME} is already running; a fresh one-time link for the browser:\n"
                  f"  {link(prev['port'], code)}")
            return 0
        if why == "window":
            print(f"{edition.NAME} is already running with a window of its own: it doesn't pair browsers "
                  "(stop it with `decomp stop` to serve instead)")
            return 0
        print(f"{edition.NAME} is already running, but it couldn't make a link: {why}", file=sys.stderr)
        return 1
    if prev:
        try:
            shown = _call(prev, "/api/window", {})
        except (OSError, ValueError):
            shown = {}
        if shown.get("serve"):  # `decomp serve` runs it, with no window to open
            print(f"{edition.NAME} is already running with no window (`decomp serve`): run `decomp serve` again for "
                  "a link that pairs a browser")
        else:
            print(f"{edition.NAME} is already running"
                  + ("" if shown.get("window") else ": its window couldn't open (see above)"))
        return 0
    if not serve and window.wanted() and (why := window.missing()):
        log.error("no window: %s", why)
        print(why, file=sys.stderr)
        window.tell_desktop(f"{edition.NAME} can't open its window", why)
        if not restarted:
            return 1
        # an update from 1.0.2 landed here: quitting would stop the helpers mid-work; they carry on, and `decomp`
        # opens the window once the packages are in (Window.open looks again)

    sock = _listen(restarted["port"] if restarted else args.port, exact=bool(restarted))
    port = sock.getsockname()[1]
    secret = restarted["secret"] if restarted else secrets.token_urlsafe(24)
    state_file.write_text(json.dumps({"port": port, "secret": secret, "pid": os.getpid()}), encoding="utf-8")
    os.chmod(state_file, 0o600)
    cleanup.old_registrations(internal)
    net = RomNetwork(internal / "decomp.db", home)
    pair = sessions.Sessions() if serve else None
    from . import tui  # (no Textual yet: tui/__init__.py imports it only when there's a terminal to show it in)

    # under `decomp serve`, whatever ends the process (Quit in the browser, `decomp stop`, an update's restart) first
    # gives the terminal back from the TUI, or the shell it ran in is left unusable
    mcp, manager, security, quit_app = build(net, internal, port, secret, pair=pair,
                                             on_exit=tui.release if serve else None,
                                             on_stay=tui.stay if serve else None)
    app = mcp.streamable_http_app(transport_security=security, max_request_body_size=REQUEST_BODY_LIMIT, host="127.0.0.1")
    if serve:
        return _serve(app, sock, port, secret, home, pair, restarted, quit_app)
    # with a tray icon, helpers kept working without the window have a way back to it
    window.IN_TRAY = tray.start(window.open_app, quit_app)
    print(f"{edition.NAME} {__import__('decompnet').__version__}\nyour projects: {hostenv.shown_path(home)}"
          + ("\nupdated and restarted" if restarted else "\nstop with Ctrl-C, or quit it in its window"), flush=True)
    # (1.0.2 and older restart into a new version without saying: they had a browser tab, which can't follow)
    if not restarted or restarted.get("window", True):
        _open_when_ready(port)
    try:
        run_server(uvicorn.Server(server_config(app)), sockets=[sock])
    except Exception:  # quit_app ends the process at once: say why first, or the app just vanishes
        log.exception("the server stopped")
        traceback.print_exc()
    finally:
        quit_app()
    return 0


def _wait_for_a_signal() -> None:
    """For ever, a second at a time. Python runs a signal's handler on the main thread between waits; on Windows, a
    wait with no end (threading.Event().wait()) runs none, so Ctrl-C and Ctrl-Break would never stop the app."""
    while True:
        time.sleep(1)


def _serve(app, sock, port: int, secret: str, home: Path, pair, restarted, quit_app, wait=None) -> int:
    """`decomp serve` from here: the server in a background thread, the TUI in this terminal (tui/__init__.py).

    In the TUI, `q` (or Ctrl-C) and its "stop everything?" stop the app. When the TUI ends any other way (a bug in
    it), or this isn't a terminal at all (a service, a pipe), the app keeps serving: it prints the address and a
    browser link and waits for Ctrl-C. A signal from outside — `kill` (SIGTERM), the terminal going away (SIGHUP), an
    interrupt, Windows' Ctrl-Break (SIGBREAK) — stops it gracefully, as Quit does: helpers stopped, progress saved,
    the terminal given back."""
    import logging
    import signal

    import uvicorn

    from . import tui

    log = logging.getLogger("decompdecomp")  # (support.file_log set it up in run)
    stopping = threading.Lock()

    def stop_on(signum, frame) -> None:
        if stopping.acquire(blocking=False):  # (once: a second signal while it stops changes nothing)
            log.info("%s: stopping", signal.Signals(signum).name)
            threading.Thread(target=quit_app, name="stop", daemon=True).start()  # not here: the TUI's loop is

    for name in ("SIGTERM", "SIGHUP", "SIGINT", "SIGBREAK"):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), stop_on)
    server = uvicorn.Server(server_config(app))

    def serving() -> None:
        """The server's thread. If it ends (a failed start or lifespan, a crash), the app ends, as it did when the
        server ran on the main thread: otherwise the TUI would poll a dead server, or the printed link lead nowhere."""
        try:
            run_server(server, sockets=[sock])
        except BaseException:
            log.exception("the server stopped")
        else:
            log.error("the server stopped")
        if stopping.acquire(blocking=False):
            print("the server stopped (see the log): decompdecomp stops", file=sys.stderr, flush=True)
            quit_app()

    threading.Thread(target=serving, daemon=True, name="server").start()
    try:
        try:
            ended = tui.run(port, secret, pair.new_code, name=edition.NAME, home=hostenv.shown_path(home))
        except Exception:  # the TUI couldn't start: the browser can still reach the app, so it keeps serving
            log.exception("the TUI couldn't start")
            ended = "it couldn't start"
        if ended == "stop":
            return 0  # (the finally below: decompdecomp and its agents stop, as the TUI asked first)
        if ended is not None:
            log.error("the TUI ended (%s); decompdecomp keeps serving the browser", ended)
            print(f"the TUI ended ({ended}: see the log); decompdecomp keeps running", flush=True)
        print(f"{edition.NAME} {__import__('decompnet').__version__}\nyour projects: {hostenv.shown_path(home)}"
              + f"\nserving the GUI to a browser through an SSH tunnel (ssh -L {port}:127.0.0.1:{port});"
              + f" open this link there, once, within {sessions.CODE_SECONDS // 60} minutes:\n  {link(port, pair.new_code())}"
              + "\n(`decomp serve` again, in another shell, shows a fresh one)"
              + ("\nupdated and restarted" if restarted else "\nstop with Ctrl-C"), flush=True)
        (wait or _wait_for_a_signal)()  # the server's thread serves; a signal ends the process (stop_on)
    except Exception:
        log.exception("the server stopped")
        traceback.print_exc()
    finally:
        if stopping.acquire(blocking=False):
            quit_app()
        else:  # a signal's stop, or the server's end, is ending the process already: wait for it, not a second stop
            (wait or _wait_for_a_signal)()
    return 0


def run_server(server, sockets: list[socket.socket] | None = None) -> None:
    """Run a uvicorn Server, using SelectorEventLoop on Windows so a reset before AcceptEx doesn't close the listener.

    CPython's Windows proactor closes the listening socket on transient AcceptEx failures such as WinError 64 when a
    queued client aborts before accept completes (#348, CPython #93821), leaving the process alive with a dead
    listener. Paired with WINDOWS_BACKLOG and WINDOWS_CONCURRENCY in server_config, SelectorEventLoop drains resets in
    small batches and limits connections with requests in progress without overflowing Windows select()'s 512-socket
    limit (idle sockets that never send a request rely on serve_room()'s crash logging and cleanup).
    """
    if sys.platform == "win32":
        import asyncio

        with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
            runner.run(server.serve(sockets=sockets))
    else:
        server.run(sockets=sockets)


def server_config(app, **options):
    """The web server's settings. Its own logging setup gives its loggers a terminal of their own, so an error
    inside it ("Exception in ASGI application") never reached the app's log: none of its own setup, then, and
    its messages go where every other one goes (support.file_log). No line per request: the page asks every second.
    When the server is stopped (Ctrl-C or `kill` to the app with a window, which uvicorn takes itself), the requests
    still running may finish, but only for SHUTDOWN_GRACE_SECONDS: a helper's open MCP stream, or a request that
    hangs, would otherwise keep the app up for good. `decomp stop`, and a signal to `decomp serve` (_serve), don't wait
    at all: quit_app ends the process."""
    import logging

    import uvicorn

    logging.getLogger("uvicorn").setLevel(logging.WARNING)
    defaults = {"log_config": None, "access_log": False, "timeout_graceful_shutdown": SHUTDOWN_GRACE_SECONDS}
    if sys.platform == "win32":
        # Windows select() handles at most ~512 sockets: SelectorEventLoop drains up to backlog + 1 per tick on
        # Python 3.13+ (3.12 uses backlog), so uvicorn's 2048 default would raise ValueError under a burst of resets
        # (#348). limit_concurrency limits connections once an HTTP request arrives (#361); idle connections that
        # never send anything still count toward select() and are handled by serve_room()'s logging and cleanup.
        defaults["backlog"] = WINDOWS_BACKLOG
        defaults["limit_concurrency"] = WINDOWS_CONCURRENCY
    defaults.update(options)
    return uvicorn.Config(app, **defaults)


def update_cmd(args) -> int:
    """Look for a newer decompdecomp and install it (the running app restarts into it)."""
    from . import updates

    running = _state(home_dir() / ".decomp" / "server.json")
    found = updates.check()
    cur = found["current"]
    where = f" ({cur['branch']} @ {(cur.get('commit') or '?')[:7]})" if cur["channel"] == "branch" else ""
    if found.get("error"):
        print(found["error"])
        return 1
    if not found["available"]:
        print(f"decompdecomp {cur['version']}{where} is up to date")
        return 0
    latest = found["latest"]
    print(f"update: {latest.get('version') or ''} {('@ ' + latest['commit'][:7]) if latest.get('commit') else ''}".strip())
    for note in found.get("notes") or []:
        print(f"  - {note}")
    if args.check:
        return 0
    if running:  # the app installs it and restarts itself
        try:
            _call(running, "/api/update", {"apply": True}, timeout=120)
        except urllib.error.HTTPError as e:
            raise SystemExit(json.loads(e.read() or b"{}").get("error") or str(e)) from None
        print("decompdecomp is installing the update and restarts when it's done")
        return 0
    updates.install(found, log=print)
    print("updated")
    return 0


def install_info(args) -> int:
    """Remember how decompdecomp was installed (by the installers): where its updates come from."""
    from . import updates

    print(json.dumps(updates.record(args.channel, args.branch, args.commit, args.repo)))
    return 0


def setup(args) -> int:
    """Install what decompdecomp needs on this computer: the free compilers and the draft decompiler."""
    from .. import toolchains

    use_own_wine_prefix()
    plat = toolchains.current_platform()
    print(f"Setting up decompdecomp tools for {plat}")
    if why := toolchains.unsupported_cpu():
        print(f"  ! {why}: the games can be imported and looked at here, not matched")
    for tid in ("gcc-2.7.2-kmc", "m2c", "decomp-permuter", "objdiff-cli"):
        tc = toolchains.get(tid)
        if not tc.supported:
            print(f"  - {tc.name}: no build for {plat} (projects that need it can't be matched here yet)")
            continue
        try:
            toolchains.install(tid, log=lambda line: print(f"  {line}"))
        except Exception as e:  # keep going: the app shows what's missing
            print(f"  ! {tc.name}: {e}")
    print("  IDO (most first-party games) is proprietary: install it from the app if you accept its license.")
    if why := window.missing():
        print(f"  ! {why}")
    return 0


def stop(args) -> int:
    """Quit the running app of this home, and say so only once it has: it used to say "stopped" to a 1.0.2 app
    that refused the request and kept running."""
    running = _state(home_dir() / ".decomp" / "server.json")
    if running is None:
        print(f"{edition.NAME} is not running")
        return 0
    try:
        _call(running, "/api/quit", {}, timeout=5)
    except OSError:
        pass
    for _ in range(int(QUIT_WAIT_SECONDS / QUIT_POLL_SECONDS)):
        if not _alive(running["port"]):
            print(f"{edition.NAME} stopped")
            return 0
        time.sleep(QUIT_POLL_SECONDS)
    pid = running.get("pid")
    print(f"{edition.NAME} didn't stop" + (f": end it with `kill {pid}`" if pid else ""), file=sys.stderr)
    return 1


def shortcut(args) -> int:
    from .launcher import install_launcher

    print(install_launcher())
    return 0


def link(port: int, code: str) -> str:
    """`decomp serve`'s one-time link, as it's opened through the tunnel."""
    return f"http://127.0.0.1:{port}/pair?code={code}"


def serve(args) -> int:
    """`decomp serve`: the app itself with no window and no tray icon, for a machine without a desktop (the server,
    the agents, the autopilot). Run it inside `screen` or `tmux` to keep it after logging out; the GUI reaches a
    browser through an SSH tunnel, paired by the one-time link it prints (sessions.py)."""
    return run(args, serve=True)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="decomp", description="decompdecomp: AI agents decompile the games you own, byte for byte")
    ap.add_argument("--port", type=int, default=edition.FIRST_PORT, help=argparse.SUPPRESS)
    # what 1.0.2 and older pass when they restart into an update: refusing it would end the app mid-update
    ap.add_argument("--no-browser", action="store_true", help=argparse.SUPPRESS)
    sub = ap.add_subparsers(dest="cmd")
    sub.add_parser("setup", help="install the compilers and tools this computer needs")
    sub.add_parser("stop", help="quit the running app (and every helper it started)")
    sub.add_parser("shortcut", help="add decompdecomp to your apps menu")
    sub.add_parser("serve", help="run without a window, on a server: the GUI in a browser through an SSH tunnel")
    up = sub.add_parser("update", help="install the newest decompdecomp (the running app restarts into it)")
    up.add_argument("--check", action="store_true", help="only say whether there is one")
    ii = sub.add_parser("install-info", help=argparse.SUPPRESS)  # the installers: where updates come from
    ii.add_argument("--channel", choices=["release", "branch"], default="release")
    ii.add_argument("--branch", default="")
    ii.add_argument("--commit", default="")
    ii.add_argument("--repo", default="decompteam/decompdecomp")
    args = ap.parse_args(argv)
    __import__("decompnet").utf8_output()
    __import__("decompnet.limits").limits.no_core_dumps()
    return {"setup": setup, "stop": stop, "shortcut": shortcut, "serve": serve, "update": update_cmd,
            "install-info": install_info}.get(args.cmd, run)(args)


if __name__ == "__main__":
    sys.exit(main())
