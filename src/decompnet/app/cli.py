"""`decomp`: open decompdecomp in its window (starting the app, or bringing the running one's window to the front).

`decomp serve` runs the same engine as a localhost webserver without a window or tray. The other commands act on the app: `decomp stop`, `decomp update`, `decomp setup` (the
free compilers and tools), `decomp shortcut` (the apps menu entry), `decomp commit` and `decomp push` (a project's
save repository). A development copy (run from a git checkout) is
a separate app with its own home, port and wine prefix, and never touches the installed one (edition.py).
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
from . import edition, tray, web_login, window
from .shutdown_progress import RUNTIME_STOP_SECONDS, SHUTDOWN_SECONDS

PORTS_TO_TRY = 50
OLD_COOKIE = "decomp_live"  # 1.0.2 and older took the secret in this cookie
HEALTH_TIMEOUT_SECONDS = 1.5
QUIT_WAIT_SECONDS = SHUTDOWN_SECONDS + RUNTIME_STOP_SECONDS + 10
QUIT_POLL_SECONDS = 0.1
READY_WAIT_SECONDS = 20
READY_POLL_SECONDS = 0.2
REQUEST_BODY_LIMIT = 80 * 1024 * 1024  # a game file sent by the GUI's import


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
    instance is one per home: a development copy (~/Decomp-RetroReversing-dev) never meets the installed app (~/Decomp-RetroReversing)."""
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
    else:
        if (pid := _hung_app(state_file.parent)) is not None:
            from . import instance_lock
            log(f"decompdecomp {running} didn't quit when asked; stopping it (pid {pid})")
            instance_lock.end(pid, RUNTIME_STOP_SECONDS + 10, log=log)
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
                sock.listen(128)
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


def run(args) -> int:
    from . import native_library
    # first of all: `support` already imports the repair library, whose modules choose a kernel once, when imported
    native_library.ensure_kernels()

    from .support import file_log

    headless = getattr(args, 'cmd', None) == 'serve' or os.environ.get('DECOMP_SERVE') == '1'
    if headless:
        if not 1 <= args.port <= 65535:
            print('Choose a server port between 1 and 65535.', file=sys.stderr)
            return 2
        os.environ.update(DECOMP_SERVE='1', DECOMP_WINDOW='0', DECOMP_TRAY='0')
    use_own_wine_prefix()
    home = home_dir()
    from .data_directories import preferred
    if not os.environ.get('DECOMP_HOME') and preferred() and not home.is_dir():
        message = f'The remembered project directory is unavailable: {home}. Connect its drive or choose a directory using DECOMP_HOME.'
        print(message, file=sys.stderr);window.tell_desktop(edition.NAME, message)
        return 1
    internal = home / ".decomp"
    internal.mkdir(parents=True, exist_ok=True)
    log = file_log(internal / "logs" / "decomp.log")  # from the first line on: whatever stops the app is in it
    from . import build_info
    log.info("%s %s starting (%s)", edition.NAME, build_info.label(), sys.executable)
    from . import gc_tuning
    gc_tuning.install(log)
    from . import comparison_pool
    comparison_pool.enable(home)  # compiler comparisons judge their profiles in worker processes
    from . import diagnostics
    diagnostics.install(internal, log)  # hard crashes, and every thread's stack on SIGUSR1, for `decomp diagnostics`
    if why := native_library.unavailable(native_library.package_folder()):
        log.info("the repair library is not compiled here: %s", why)
    from .. import spawner
    spawner.install()  # macOS: no subprocess forks the app (spawner.py says why)
    print(f"Starting {edition.NAME} {__import__('decompnet').__version__}…", flush=True)
    if sys.platform == "win32" and not os.environ.get("DECOMP_HOME"):  # a test or experiment leaves the user's alone
        from .launcher import update_windows_command
        try:
            if updated := update_windows_command():
                log.info("updated the old decomp command: %s", updated)
        except OSError:
            log.exception("couldn't update the old decomp command")
    state_file = internal / "server.json"
    restarted = _restart_state()
    if headless and not restarted and (existing := _state(state_file)):
        return _fresh_link(existing)
    prev = None if restarted else replace_older(state_file)
    if prev:
        if prev.get('mode') == 'serve':
            print(f"decompdecomp is serving http://127.0.0.1:{prev['port']}/. Use that browser page.")
            return 0
        try:
            shown = _call(prev, "/api/window", {}).get("window")
        except (OSError, ValueError):
            shown = False
        print(f"{edition.NAME} is already running" + ("" if shown else ": its window couldn't open (see above)"))
        return 0
    if window.wanted() and (why := window.missing()):
        log.error("no window: %s", why)
        print(why, file=sys.stderr)
        window.tell_desktop(f"{edition.NAME} can't open its window", why)
        if not restarted:
            return 1
        # an update from 1.0.2 landed here: quitting would stop the helpers mid-work; they carry on, and `decomp`
        # opens the window once the packages are in (Window.open looks again)

    # Migration can legitimately take longer than health discovery. Keep another
    # launcher from starting a second server/workers while this home is opening.
    from ..writer_gate import WriterGate
    from . import instance_lock
    instance = WriterGate(internal / 'server-instance')
    if instance.path is not None:
        instance_lock.clear(instance.path, log=lambda line: (print(line, flush=True), log.warning(line)))
    with instance.hold(blocking=bool(restarted) and not restarted.get('switch_home',False)) as admitted:
        if not admitted:
            print('decompdecomp is already starting for this home. Wait for its database upgrade to finish; '
                  'if it never opens, `decomp stop` ends it.')
            return 0
        if instance.path is not None:
            instance_lock.claim(instance.path)
        return _start(args,home,internal,state_file,log,restarted,headless)


def _start(args,home,internal,state_file,log,restarted,headless):
    from .startup_steps import ready, step
    with step("Loading the app"):
        from . import cleanup, mcp_gateway, tool_reader
        from .engine import RomNetwork
        from .runtime_server import Server
        from .server import build

    def gateway_error(error):
        message = str(error)
        log.error("%s", message)
        print(message, file=sys.stderr, flush=True)
        if not headless and window.wanted():
            window.tell_desktop(f"{edition.NAME} can't start its MCP gateway", message)
        return 1

    warnings = []

    def gateway_warning(message):
        log.warning("%s", message)
        print(message, file=sys.stderr, flush=True)
        warnings.append(message)

    try:
        with step("Checking the agents' MCP gateway"):
            executable = mcp_gateway.startup_program(warn=gateway_warning)
    except (OSError, RuntimeError, ValueError) as error:
        return gateway_error(error)

    if executable is not None:
        os.environ["DECOMP_ACTIVE_MCP_GATEWAY"] = str(executable.resolve())
    if warnings and not headless and window.wanted():
        window.tell_desktop(f"{edition.NAME} gateway update", "\n\n".join(warnings))

    sock = _listen(restarted["port"] if restarted else args.port, exact=bool(restarted) or headless)
    port = sock.getsockname()[1]
    secret = restarted["secret"] if restarted else secrets.token_urlsafe(24)
    state_file.write_text(json.dumps({"port": port, "secret": secret, "pid": os.getpid(), "mode": "serve" if headless else "desktop"}), encoding="utf-8")
    os.chmod(state_file, 0o600)
    cleanup.old_registrations(internal)
    cleanup.stale_uploads(internal)
    from .. import compiler_processes
    compiler_processes.configure(internal / "compiler-processes")
    from ..store import CorruptDatabaseError
    try:
        with step("Opening the projects' databases (upgrades them first when needed)"):
            net = RomNetwork(internal / "decomp.db", home,project_databases=True)
    except CorruptDatabaseError as error:
        sock.close()
        state_file.unlink(missing_ok=True)
        log.exception('Database corruption prevented startup')
        print(str(error), file=sys.stderr, flush=True)
        return 1
    # Read-only tools run in a separate process behind the gateway.
    window_reads = not headless and mcp_gateway.window_wanted()
    gateway = reader = None
    if executable is not None:
        try:
            with step("Starting the agents' MCP gateway"):
                reader = tool_reader.start(net, internal, {"secret": secret, "port": port} if window_reads else None)
                gateway = mcp_gateway.start(port, internal / "logs" / "mcp-gateway.log", internal / "mcp-gateway.port",
                                            reader=reader, window=window_reads, window_secret=secret, executable=executable)
                if gateway is not None and gateway.slots_port and gateway.slots_secret:
                    from .. import compiler
                    try:
                        compiler.attach_slot_broker("127.0.0.1", gateway.slots_port, gateway.slots_secret)
                    except Exception:
                        log.warning("Could not attach Rust compile-slot broker; using local admission", exc_info=True)
        except (OSError, RuntimeError, ValueError) as error:
            if reader is not None:
                reader.stop()
            sock.close()
            state_file.unlink(missing_ok=True)
            return gateway_error(error)
    if os.environ.get('DECOMP_OFFLOAD', '1') != '0':
        from . import offload
        offload.install()  # the repair families run in the proposal subprocess, not in this interpreter
    from . import tui  # (no Textual yet: tui/__init__.py imports it only when there's a terminal to show it in)
    serving = {"headless": True, "on_exit": tui.release, "on_stay": tui.stay} if headless else {}
    mcp, manager, security, quit_app = build(net, internal, port, secret, mcp_url=gateway.url if gateway else None,
                                             reader=reader, gateway=gateway, **serving)
    if restarted and restarted.get('switch_home'):
        from .data_directories import remember
        remember(home,selected=True)
    # Behind the gateway the app's MCP keeps no sessions: either side can restart without breaking the other.
    app = mcp.streamable_http_app(transport_security=security, max_request_body_size=REQUEST_BODY_LIMIT, host="127.0.0.1",
                                  stateless_http=gateway is not None, json_response=gateway is not None)
    from ..mcp_acknowledgments import Acknowledgments
    from ..ui_diagnostics import Diagnostics
    app = Acknowledgments(Diagnostics(app, stack_path=internal / "logs" / "event-loop-stacks.log"))
    # with a tray icon, helpers kept working without the window have a way back to it
    window.IN_TRAY = False
    if not headless:  # (on its own thread: the main thread never waits for the icon)
        tray.start_in_background(window.open_app, quit_app, lambda shown: setattr(window, 'IN_TRAY', shown))
    print(f"{edition.NAME} {__import__('decompnet').__version__}\nyour projects: {hostenv.shown_path(home)}"
          + ("\nproject directory switched" if restarted and restarted.get("switch_home") else "\nupdated and restarted" if restarted else "" if headless else "\nstop with Ctrl-C, or quit it in its window"), flush=True)
    # (1.0.2 and older restart into a new version without saying: they had a browser tab, which can't follow)
    if headless:
        print(f"Server: http://127.0.0.1:{port}/\nWeb sign-in code: {net.web_login.code}", flush=True)
    elif not restarted or restarted.get("window", True):
        _open_when_ready(port)
    ready()
    from . import native_library
    native_library.compiler.start()  # the rest of the repair library, in the background
    native_library.repair_library.start()  # and its Rust engine, built from the pinned source
    from . import rt64_autobuild
    rt64_autobuild.build.start()  # macOS: the RT64 adapter for N64ModernRuntime's Play, once per change
    if headless:
        try:
            return _serve(app, sock, port, secret, home, net.web_login, restarted, quit_app)
        finally:
            from .. import compiler
            compiler.detach_slot_broker()
            if gateway is not None:
                gateway.stop()
            if reader is not None:
                reader.stop()
    try:
        Server(server_config(app), quit_app).run(sockets=[sock])
    except Exception:  # quit_app ends the process at once: say why first, or the app just vanishes
        log.exception("the server stopped")
        traceback.print_exc()
    finally:
        from .. import compiler
        compiler.detach_slot_broker()
        if gateway is not None:
            gateway.stop()
        if reader is not None:
            # (it ended only when it noticed the app had gone, still holding its log open: on Windows the portable
            # build's check couldn't remove its scratch home, WinError 32 on tool-reader.log)
            reader.stop()
        quit_app()
    return 0


def _fresh_link(existing: dict) -> int:
    """`decomp serve` while this home's app already serves: a fresh one-time sign-in link to it (web_login.new_code),
    for a browser on another machine or through another tunnel, instead of a second app."""
    try:
        link = _call(existing, "/api/web-link", {}).get("link")
    except (OSError, ValueError, KeyError):  # (an app with its own window and the web sign-in off: 404)
        link = None
    if not link:
        print(f"This home already has a running app at http://127.0.0.1:{existing['port']}/, with its web sign-in off. "
              "Turn it on in its Settings, stop it with `decomp stop`, or set DECOMP_HOME to a different folder.", file=sys.stderr)
        return 1
    print(f"{edition.NAME} is already serving this home at http://127.0.0.1:{existing['port']}/.\n"
          f"Open this link once, within {web_login.LINK_SECONDS // 60} minutes, to sign a browser in:\n  {link}", flush=True)
    return 0


def _wait_for_a_signal() -> None:
    """For ever, a second at a time. Python runs a signal's handler on the main thread between waits; on Windows, a
    wait with no end (threading.Event().wait()) runs none, so Ctrl-C and Ctrl-Break would never stop the app."""
    while True:
        time.sleep(1)


def _serve(app, sock, port: int, secret: str, home: Path, login, restarted, quit_app, wait=None) -> int:
    """`decomp serve` from here: the server in a background thread, the TUI in this terminal (tui/__init__.py).

    In the TUI, `q` (or Ctrl-C) and its "stop everything?" stop the app. When the TUI ends any other way (a bug in
    it), or this isn't a terminal at all (a service, a pipe), the app keeps serving: it prints the address and a
    one-time sign-in link and waits for Ctrl-C. A signal from outside (SIGTERM, SIGHUP, an interrupt, Windows'
    Ctrl-Break) stops it gracefully, as Quit does: helpers stopped, progress saved, the terminal given back."""
    import logging
    import signal

    from . import tui, updates

    log = logging.getLogger("decompdecomp")  # (support.file_log set it up in run)
    stopping = threading.Lock()
    updates.BEFORE_EXEC = tui.release  # an update's restart replaces the process: the terminal back first

    def stop_on(signum, frame) -> None:
        if stopping.acquire(blocking=False):  # (once: a second signal while it stops changes nothing)
            log.info("%s: stopping", signal.Signals(signum).name)
            threading.Thread(target=quit_app, name="stop", daemon=True).start()  # not here: the TUI's loop is

    for name in ("SIGTERM", "SIGHUP", "SIGINT", "SIGBREAK"):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), stop_on)
    from .runtime_server import Server
    server = Server(server_config(app), quit_app)

    def serving() -> None:
        """The server's thread. If it ends (a failed start, a crash), the app ends, as it did when the server ran on
        the main thread: otherwise the TUI would poll a dead server, or the printed link lead nowhere."""
        try:
            server.run(sockets=[sock])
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
            ended = tui.run(port, secret, login.new_code, name=edition.NAME, home=hostenv.shown_path(home))
        except Exception:  # the TUI couldn't start: the browser can still reach the app, so it keeps serving
            log.exception("the TUI couldn't start")
            ended = "it couldn't start"
        if ended == "stop":
            return 0  # (the finally below: decompdecomp and its agents stop, as the TUI asked first)
        if ended is not None:
            log.error("the TUI ended (%s); decompdecomp keeps serving the browser", ended)
            print(f"the TUI ended ({ended}: see the log); decompdecomp keeps running", flush=True)
        print(f"serving the GUI to a browser; through an SSH tunnel: ssh -L {port}:127.0.0.1:{port}"
              f"\nopen this link there, once, within {web_login.LINK_SECONDS // 60} minutes:\n  {link(port, login.new_code())}"
              "\n(`decomp serve` again, in another shell, shows a fresh one)"
              + ("\nupdated and restarted" if restarted else "\nstop with Ctrl-C or `decomp stop`"), flush=True)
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


def link(port: int, code: str) -> str:
    """`decomp serve`'s one-time sign-in link (web_login.new_code), as it's opened here or through a tunnel."""
    return f"http://127.0.0.1:{port}/pair?code={code}"


KEEP_ALIVE = 75  # seconds; longer than every client pool that reuses connections to the app (gateway: 30 s)


def server_config(app):
    """The web server's settings. Its own logging setup gives its loggers a terminal of their own, so an error
    inside it ("Exception in ASGI application") never reached the app's log: none of its own setup, then, and
    its messages go where every other one goes (support.file_log). No line per request: the page asks every second.

    Keep-alive outlasts the gateway's pooled connections (30 s idle, gateway/src/window.rs and main.rs): with
    uvicorn's 5 s default the app closed connections the gateway still held, and a request sent on one as it closed
    failed with "decompdecomp isn't answering (client error (SendRequest))", the Commit saved progress panel
    losing its job while the job carried on (most often on a busy machine, where the close arrives late)."""
    import logging

    import uvicorn

    logging.getLogger("uvicorn").setLevel(logging.WARNING)
    return uvicorn.Config(app, log_config=None, access_log=False, timeout_graceful_shutdown=5,
                          timeout_keep_alive=KEEP_ALIVE)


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


def hosted_export(args) -> int:
    from ..hosted_export import main as export
    return export(args.slug, args.dir, home_dir())


def hosted_link(args) -> int:
    from .hosted_sync import main as link
    return link(args, home_dir() / ".decomp")


def hosted_publish(args) -> int:
    if not args.token:
        print("hosted-publish needs --token (an admin's token on the server) or DECOMP_HOSTED_TOKEN", file=sys.stderr)
        return 2
    from ..hosted_export import publish_main
    return publish_main(args.slug, args.server, args.token, home_dir())


def lend_pair(args) -> int:
    from .lend_pairing import main as pairing
    return pairing(args, home_dir() / ".decomp")


def judge_worker(args) -> int:
    from ..hosted_judge import main as judge
    return judge(home_dir(), Path(args.packs) if args.packs else None, Path(args.cache) if args.cache else None)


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
    for tid in ("gcc-2.7.2-kmc", "m2c", "decomp-permuter", "objdiff-cli", "mupenre"):
        tc = toolchains.get(tid)
        if not tc.supported:
            print(f"  - {tc.name}: no build for {plat} (projects that need it can't be matched here yet)")
            continue
        try:
            toolchains.install(tid, log=lambda line: print(f"  {line}"))
        except Exception as e:  # keep going: the app shows what's missing
            print(f"  ! {tc.name}: {e}")
    # compilers installed before their sources were pinned get them now (a failure is only reported: retried next time)
    toolchains.fetch_missing_sources(log=lambda line: print(f"  {line}"))
    from . import mcp_gateway
    try:
        mcp_gateway.install(log=lambda line: print(f"  {line}"))
    except Exception as e:  # report setup failures alongside the other tools
        print(f"  ! MCP gateway: {e}")
    print("  IDO (most first-party games) is proprietary: install it from the app if you accept its license.")
    if why := window.missing():
        print(f"  ! {why}")
    return 0


def _hung_app(internal: Path) -> int | None:
    """This home's app when it holds the instance lock but its server doesn't answer (16 November 2026: a fork
    stuck before exec held its request lanes for hours, and nothing answered, quit included)."""
    from ..writer_gate import WriterGate
    from . import instance_lock
    lock = WriterGate(internal / 'server-instance').path
    return instance_lock.hung_owner(lock) if lock is not None else None


def stop(args) -> int:
    """Quit the running app of this home, and say so only once it has: it used to say "stopped" to a 1.0.2 app
    that refused the request and kept running. One that doesn't answer, or doesn't quit when asked, is ended:
    asked by SIGTERM (its shutdown has a hard deadline), then SIGKILL."""
    from . import instance_lock
    internal = home_dir() / ".decomp"
    running = _state(internal / "server.json")
    if running is None:
        if (pid := _hung_app(internal)) is None:
            print(f"{edition.NAME} is not running")
            return 0
        print(f"{edition.NAME} is running (pid {pid}) but doesn't answer; stopping it.")
    else:
        try:
            _call(running, "/api/quit", {}, timeout=5)
        except OSError:
            pass
        for _ in range(int(QUIT_WAIT_SECONDS / QUIT_POLL_SECONDS)):
            if not _alive(running["port"]):
                print(f"{edition.NAME} stopped")
                return 0
            time.sleep(QUIT_POLL_SECONDS)
        if (pid := _hung_app(internal)) is None:
            print(f"{edition.NAME} didn't stop", file=sys.stderr)
            return 1
        print(f"{edition.NAME} didn't quit when asked; stopping it (pid {pid}).")
    if instance_lock.end(pid, QUIT_WAIT_SECONDS):
        print(f"{edition.NAME} stopped")
        return 0
    print(f"{edition.NAME} didn't stop: end it with `kill -9 {pid}`", file=sys.stderr)
    return 1


def diagnostics_cmd(args) -> int:
    """Zip the logs for a bug report. Works with the app running, hung or not running at all: a hung app is first
    asked (SIGUSR1) for every thread's stack, which is what shows where it is stuck."""
    from . import diagnostics
    internal = home_dir() / ".decomp"
    running = _state(internal / "server.json")
    pid = (running or {}).get("pid") or _hung_app(internal) or 0
    if pid and diagnostics.dump_running(int(pid), internal):
        print(f"asked the running app (pid {pid}) for its thread stacks")
    path = diagnostics.bundle(internal, stacks=False)
    print(f"Wrote {path}\nAttach it to a new issue at https://github.com/RetroReversing/decompdecomp/issues/new "
          f"(it holds no API keys, and your home folder and name are removed).")
    if not getattr(args, "no_open", False):
        diagnostics.reveal(path)
    return 0


IMPORT_POLL_SECONDS = 0.5


def _listening(port: int) -> bool:
    """Whether anything still accepts connections on the port (the app, however busy)."""
    try:
        socket.create_connection(("127.0.0.1", port), timeout=2).close()
        return True
    except OSError:
        return False


def import_cmd(args) -> int:
    """A game the user owns made a project by the running app, as dropping it on the home page does: the app imports
    it from where it is (a ROM, a disc image, a PC game's folder), and this prints the import's log as it goes and the
    project's slug at the end. The app must be running (this asks it, with server.json's secret, as `decomp stop`
    does): an import is the app's work, its database and its jobs, and two processes writing them would collide."""
    import urllib.parse
    game = Path(args.path).expanduser().resolve()
    if not game.exists():
        print(f"no file or folder at {game}", file=sys.stderr)
        return 2
    running = _state(home_dir() / ".decomp" / "server.json")
    if running is None:
        print(f"{edition.NAME} isn't running for {home_dir()}: start it (`decomp`), then import again", file=sys.stderr)
        return 1
    if not args.yes:
        answer = input(f"Is {game.name} your own legally obtained copy of the game? [y/N] ") if sys.stdin.isatty() else ""
        if answer.strip().lower() not in ("y", "yes"):
            print("not imported: confirm that the game is your own copy (or pass --yes)", file=sys.stderr)
            return 1
    query = {"path": str(game), "confirmed": "1"}
    if args.name:
        query["name"] = args.name
    if args.toolchain:
        query["toolchain"] = args.toolchain
    try:
        started = _call(running, "/api/import?" + urllib.parse.urlencode(query), {}, timeout=60)
    except urllib.error.HTTPError as e:
        try:
            message = json.loads(e.read() or b"{}").get("error") or str(e)
        except ValueError:
            message = str(e)
        print(f"not imported: {message}", file=sys.stderr)
        return 1
    except OSError as e:
        print(f"{edition.NAME} didn't answer: {e}", file=sys.stderr)
        return 1
    job_id = started.get("job")
    print(f"importing {game.name} into {home_dir()} (job {job_id})")
    if args.no_wait:
        return 0
    shown = 0
    while True:
        try:
            job = _call(running, "/api/job?id=" + urllib.parse.quote(str(job_id)), timeout=30)
        except OSError as e:
            # a busy app (an import's heaviest steps) can answer late, /health too: ask again while it still listens
            if _listening(running["port"]):
                time.sleep(IMPORT_POLL_SECONDS)
                continue
            print(f"{edition.NAME} stopped answering ({e}); the import may not have finished", file=sys.stderr)
            return 1
        log = job.get("log") or []
        for line in log[shown:]:
            print(line)
        shown = len(log)
        state = job.get("state")
        if state == "done":
            print(f"imported: {(job.get('result') or {}).get('slug', '')}")
            return 0
        if state in ("error", "cancelled"):
            print(f"not imported: {job.get('error') or state}", file=sys.stderr)
            return 1
        time.sleep(IMPORT_POLL_SECONDS)


AGENTS_WAIT_SECONDS = 30.0


def agents_cmd(args) -> int:
    """The running app's helpers, from the command line: list them, start new ones, restart stopped or paused ones.
    It asks the app as the window does (server.json's secret, as `decomp stop` and `decomp import`): the helpers are
    the app's processes, and only it starts them."""
    import urllib.parse
    # A busy app (just started, or at work) can take seconds to answer /health: wait for it, up to AGENTS_WAIT.
    deadline = time.monotonic() + AGENTS_WAIT_SECONDS
    while (running := _state(home_dir() / ".decomp" / "server.json")) is None and time.monotonic() < deadline:
        if not (home_dir() / ".decomp" / "server.json").is_file():
            break
        time.sleep(1)
    if running is None:
        print(f"{edition.NAME} isn't running for {home_dir()} (or didn't answer in {AGENTS_WAIT_SECONDS:.0f} s): "
              "start it (`decomp`) first", file=sys.stderr)
        return 1

    def ask(path, body=None, timeout=60):
        try:
            return _call(running, path, body, timeout=timeout)
        except urllib.error.HTTPError as e:
            try:
                message = json.loads(e.read() or b"{}").get("error") or str(e)
            except ValueError:
                message = str(e)
            raise SystemExit(f"{edition.NAME} refused: {message}") from None
        except OSError as e:
            raise SystemExit(f"{edition.NAME} didn't answer: {e}") from None

    def helpers(slug):
        return ask("/api/live?" + urllib.parse.urlencode({"slug": slug, "only": "sessions"}), timeout=60).get("sessions") or []

    try:
        if args.action == "list":
            shown = helpers(args.project)
            for h in shown:
                print(f"{h['id']}\t{h['state']:<8}\t{h.get('agent') or h.get('kind_name')}\t{h.get('model') or ''}\t"
                      f"{(h.get('why') or '')[:100]}")
            if not shown:
                print(f"no helpers on {args.project}")
            return 0
        if args.action == "start":
            options = {"model": args.model} if args.model else {}
            started = ask("/api/agents/start", {"kind": args.agent, "slug": args.project, "count": args.count,
                                                "options": options}, timeout=300)
            ids = started.get("started") or []
            print(f"started {len(ids)} {args.agent} helper{'s' if len(ids) != 1 else ''} on {args.project}: "
                  + ", ".join(map(str, ids)))
            return 0
        # restart: the ones named, else every stopped or paused one on the project (--paused: paused only)
        chosen = list(args.ids) or [h["id"] for h in helpers(args.project)
                                    if h["state"] == "paused" or (h["state"] == "stopped" and not args.paused)]
        for helper in chosen:
            ask("/api/agents/restart", {"id": str(helper)})
            print(f"restarted {helper}")
        if not chosen:
            print(f"nothing to restart on {args.project}")
        return 0
    except SystemExit as stop:
        print(stop, file=sys.stderr)
        return 1


REPOSITORY_POLL_SECONDS = 1.0


def _running_app(wait: float = AGENTS_WAIT_SECONDS) -> dict | None:
    """This home's running app, waited for up to `wait` seconds: a busy one (just started, or at work) can take
    seconds to answer /health."""
    state = home_dir() / ".decomp" / "server.json"
    deadline = time.monotonic() + wait
    while (running := _state(state)) is None and time.monotonic() < deadline and state.is_file():
        time.sleep(1)
    return running


def _ask(running: dict, path: str, body: dict | None = None, timeout: float = 60) -> dict:
    """One request to the running app, its refusal as the sentence it gave (SystemExit)."""
    try:
        return _call(running, path, body, timeout=timeout)
    except urllib.error.HTTPError as e:
        try:
            message = json.loads(e.read() or b"{}").get("error") or str(e)
        except ValueError:
            message = str(e)
        raise SystemExit(f"{edition.NAME} refused: {message}") from None
    except OSError as e:
        raise SystemExit(f"{edition.NAME} didn't answer: {e}") from None


def _follow(running: dict, job_id: str, poll: float = REPOSITORY_POLL_SECONDS) -> dict:
    """Print a job's log as it goes, and return it once it has ended (done, error or cancelled)."""
    import urllib.parse
    shown = 0
    while True:
        try:
            job = _call(running, "/api/job?id=" + urllib.parse.quote(str(job_id)), timeout=30)
        except OSError as e:
            # a busy app can answer late: ask again while it still listens
            if _listening(running["port"]):
                time.sleep(poll)
                continue
            raise SystemExit(f"{edition.NAME} stopped answering ({e}); the job may not have finished") from None
        log = job.get("log") or []
        for line in log[shown:]:
            print(line)
        shown = len(log)
        if job.get("state") in ("done", "error", "cancelled"):
            return job
        time.sleep(poll)


def _repository_job(running: dict, path: str, body: dict, what: str) -> dict:
    """Start one of the save repository's jobs as its button does, follow it, and return its result."""
    job = _follow(running, _ask(running, path, body)["job"])
    if job.get("state") != "done":
        raise SystemExit(f"{what} failed: {job.get('error') or job.get('state')}")
    return job.get("result") or {}


def repository_cmd(args) -> int:
    """Commit a project's saved progress (the save repository's Commit button) and push it (its Push button), from
    the command line. It asks the running app as the window does (server.json's secret, as `decomp agents`): the
    commit is the app's work, under its project lock and repository queue, so the app must be running, and nothing
    restarts. A push sends only commits that are already made, to the origin the repository has."""
    import urllib.parse
    running = _running_app()
    if running is None:
        print(f"{edition.NAME} isn't running for {home_dir()}: start it (`decomp`) first", file=sys.stderr)
        return 1
    try:
        if args.cmd == "commit":
            state = _repository_job(running, "/api/repository-setup",
                                    {"slug": args.project, "action": "checkpoint", "origin": ""}, "Commit")
            if not args.push:
                return 0
        else:
            state = _ask(running, "/api/repository-setup?" + urllib.parse.urlencode({"slug": args.project}))
        if not state.get("root"):
            raise SystemExit(f"{args.project} has no save repository yet: set one up in its Settings first")
        if not state.get("origin"):
            raise SystemExit(f"{args.project}'s save repository has no origin to push to: add one in its Settings")
        result = _repository_job(running, "/api/repository-push", {"slug": args.project, "folder": state["root"]}, "Push")
        if (status := result.get("status") or {}).get("destination"):
            print(f"pushed to {status['destination']}")
        return 0
    except SystemExit as stop:
        print(stop, file=sys.stderr)
        return 1


def pull_cmd(args) -> int:
    """Pull a project's save repository from its origin, as its Pull button does: the first request only checks what
    would be pulled, and --yes confirms exactly that. The app saves local progress first, combines the saved matches
    by their records, and stops for review when it can't; nothing is ever forced."""
    import urllib.parse
    running = _running_app()
    if running is None:
        print(f"{edition.NAME} isn't running for {home_dir()}: start it (`decomp`) first", file=sys.stderr)
        return 1
    try:
        state = _ask(running, "/api/repository-setup?" + urllib.parse.urlencode({"slug": args.project}))
        if not state.get("root"):
            raise SystemExit(f"{args.project} has no save repository yet: set one up in its Settings first")
        if not state.get("origin"):
            raise SystemExit(f"{args.project}'s save repository has no origin to pull from: add one in its Settings")
        body = {"slug": args.project, "folder": state["root"], "action": "pull"}
        review = _repository_job(running, "/api/repository-push", body, "Pull").get("pull_review")
        if not review:
            return 0  # (its log said there is nothing to pull)
        if not args.yes:
            print(f"nothing was pulled: run `decomp pull {args.project} --yes` to "
                  + ("merge" if review.get("merge") else "apply") + " these commits")
            return 0
        _repository_job(running, "/api/repository-push", {**body, "review": review["token"]}, "Pull")
        return 0
    except SystemExit as stop:
        print(stop, file=sys.stderr)
        return 1


def sync_cmd(args) -> int:
    """Add a project's verified matches to its rebuildable repository's build now (`decomp sync`): the build sync
    automatic match commits run hourly, started by hand. The running app does it, asked as the window asks
    (server.json's secret, as `decomp commit`): progress/ never blocks it and only a local commit is made. With
    --push, the repository's push follows, which also publishes the ByteMatch report the sync left."""
    running = _running_app()
    if running is None:
        print(f"{edition.NAME} isn't running for {home_dir()}: start it (`decomp`) first", file=sys.stderr)
        return 1
    try:
        result = _repository_job(running, "/api/repository-sync",
                                 {"slug": args.project, "folder": args.folder or "", "automatic": True}, "Sync")
        accepted, skipped = result.get("accepted") or [], result.get("skipped") or []
        commit = result.get("committed")
        print(f"{len(accepted)} match(es) added to the build, {len(skipped)} skipped"
              + (f"; committed {str(commit)[:12]}" if commit else "; nothing new to commit"))
        if args.push:
            pushed = _repository_job(running, "/api/repository-push",
                                     {"slug": args.project, "folder": result.get("folder") or args.folder or ""}, "Push")
            if (status := pushed.get("status") or {}).get("destination"):
                print(f"pushed to {status['destination']}")
        return 0
    except SystemExit as stop:
        print(stop, file=sys.stderr)
        return 1


def reimport_cmd(args) -> int:
    """Reimport a project's game (`decomp reimport`), as the project settings' Reimport game button does: the running
    app splits the game again and keeps the matches whose code is unchanged (asked as the window asks, server.json's
    secret, as `decomp commit`). Without --game it reads the original saved in the project's folder, as the button
    does when that file still checks out; a reimport already running is followed rather than started twice."""
    import urllib.parse
    running = _running_app()
    if running is None:
        print(f"{edition.NAME} isn't running for {home_dir()}: start it (`decomp`) first", file=sys.stderr)
        return 1
    try:
        state = _ask(running, "/api/reimport?" + urllib.parse.urlencode({"slug": args.project}))
        if state.get("state") == "running" and state.get("job"):
            print("a reimport of this project is already running; following it")
            job_id = state["job"]
        else:
            if not args.game and not state.get("available"):
                raise SystemExit(state.get("reason") or "the project's saved original can't be used: give the game with --game")
            body = {"slug": args.project}
            if args.game:
                body["path"] = str(Path(args.game).expanduser().resolve())
            job_id = _ask(running, "/api/reimport", body)["job"]
        job = _follow(running, job_id)
        if job.get("state") != "done":
            raise SystemExit(f"Reimport failed: {job.get('error') or job.get('state')}")
        result = job.get("result") or {}
        if "functions" in result:
            print(f"reimported {args.project}: {result['functions']} functions, {result.get('matched') or 0} matched")
        return 0
    except SystemExit as stop:
        print(stop, file=sys.stderr)
        return 1


def auto_commit_cmd(args) -> int:
    """Turn a project's automatic match commits on (bound to a checkout) or off, as its checkbox does."""
    running = _running_app()
    if running is None:
        print(f"{edition.NAME} isn't running for {home_dir()}: start it (`decomp`) first", file=sys.stderr)
        return 1
    try:
        folder = str(Path(args.folder).expanduser().resolve()) if args.folder else ""
        state = _ask(running, "/api/repository-auto-commit",
                     {"slug": args.project, "enabled": not args.off, "folder": folder})
        if not state.get("enabled"):
            print(f"automatic match commits are off for {args.project}")
        elif state.get("awaiting_checkout"):
            print(f"automatic match commits are on for {args.project}, waiting for a checkout: pass --folder")
        else:
            print(f"automatic match commits are on for {args.project}: {state.get('pending', 0)} waiting to commit")
        return 0
    except SystemExit as stop:
        print(stop, file=sys.stderr)
        return 1


def room_cmd(args) -> int:
    """Stop a room the project joined without leaving it, or start it again. Nothing is printed about the room."""
    running = _running_app()
    if running is None:
        print(f"{edition.NAME} isn't running for {home_dir()}: start it (`decomp`) first", file=sys.stderr)
        return 1
    try:
        _ask(running, "/api/collab/" + {"stop": "pause", "start": "resume"}[args.action], {"slug": args.project})
    except SystemExit as stopped:
        print(stopped, file=sys.stderr)
        return 1
    print(f"stopped {args.project}'s room, without leaving it: `decomp room start {args.project}` starts it again"
          if args.action == "stop" else f"started {args.project}'s room again")
    return 0


def _work_matches(item: dict, args) -> bool:
    """Whether a Background work row is one `decomp work` was asked about: every filter given must hold."""
    if args.kind and item.get("kind") != args.kind:
        return False
    if args.project and item.get("project") != args.project:
        return False
    text = f"{item.get('title', '')} {item.get('detail', '')}".lower()
    if args.match and args.match.lower() not in text:
        return False
    # --deep reads the row's kind and title only: an agent's detail may mention a permuter without being one.
    if args.deep and not (item.get("kind") == "permuter"
                          or (item.get("kind") in ("purpose", "job")
                              and ("permut" in str(item.get("title")).lower() or str(item.get("title")) == "offload"))):
        return False
    return True


def work_cmd(args) -> int:
    """The Background work list (what the sidebar's Background work view shows) from the command line: list its rows, or
    stop the ones a filter picks, as that view's Stop buttons do. Stopping needs a filter, so a bare `work stop`
    never stops everything; --dry-run says which rows it would stop."""
    running = _running_app()
    if running is None:
        print(f"{edition.NAME} isn't running for {home_dir()}: start it (`decomp`) first", file=sys.stderr)
        return 1
    try:
        rows = [i for i in _ask(running, "/api/background-work", timeout=120).get("items", []) if _work_matches(i, args)]
        if args.action == "list":
            for i in rows:
                print(f"{i.get('kind')}\t{i.get('key')}\t{i.get('project') or '-'}\t{i.get('state')}\t"
                      f"{'stoppable' if i.get('stoppable') else 'not stoppable'}\t{i.get('title')}: {i.get('detail')}")
            if not rows:
                print("no background work matches")
            return 0
        if not (args.kind or args.project or args.match or args.deep):
            print("say what to stop: --deep, --kind, --project or --match (`decomp work list` shows the rows)", file=sys.stderr)
            return 1
        rows = [i for i in rows if i.get("stoppable")]
        for i in rows:
            label = f"{i.get('kind')} {i.get('title')} ({i.get('project') or 'no project'}, {i.get('key')})"
            if args.dry_run:
                print(f"would stop {label}")
                continue
            try:
                _ask(running, "/api/background-work", {"kind": i["kind"], "key": i["key"]})
                print(f"stopped {label}")
            except SystemExit as refused:  # one that already finished must not keep the rest running
                print(f"{label}: {refused}", file=sys.stderr)
        if not rows:
            print("nothing stoppable matches")
    except SystemExit as stopped:
        print(stopped, file=sys.stderr)
        return 1
    return 0


def _parse_addr(value: str | None) -> int | None:
    if value is None or not str(value).strip():
        return None
    raw = str(value).strip()
    try:
        return int(raw, 16) if raw.lower().startswith("0x") else int(raw, 16)
    except ValueError as err:
        raise SystemExit(f"invalid hex address: {raw}") from err


def set_aside_cmd(args) -> int:
    """Set a function aside as assembly (or reopen a set-aside function) on the running app."""
    running = _running_app()
    if running is None:
        print(f"{edition.NAME} isn't running for {home_dir()}: start it (`decomp`) first", file=sys.stderr)
        return 1
    try:
        if args.reopen:
            _ask(running, "/api/reopen", {"slug": args.project, "name": args.function})
            print(f"reopened {args.function} in {args.project}")
        else:
            _ask(running, "/api/setaside", {
                "slug": args.project,
                "name": args.function,
                "why": args.why or "",
                "library": bool(args.library),
            })
            print(f"set aside {args.function} in {args.project}")
        return 0
    except SystemExit as stop:
        print(stop, file=sys.stderr)
        return 1


def boundary_cmd(args) -> int:
    """Preview and apply a guarded function boundary repair on the running app."""
    running = _running_app()
    if running is None:
        print(f"{edition.NAME} isn't running for {home_dir()}: start it (`decomp`) first", file=sys.stderr)
        return 1
    try:
        end = _parse_addr(args.end)
        entry = _parse_addr(args.start if args.start else args.entry)
        preview = _ask(running, "/api/boundary-repairs", {
            "slug": args.project,
            "action": "preview",
            "function": args.function,
            "repair": args.repair,
            "end": end,
            "entry": entry,
        })
        print(
            f"preview {args.function} ({args.repair}): "
            f"0x{preview['start']:08X}..0x{preview['end']:08X} "
            f"({preview['old_size']} -> {preview['new_size']} bytes)"
        )
        if args.dry_run:
            return 0
        note = args.note or f"CLI boundary repair ({args.repair})"
        _repository_job(running, "/api/boundary-repairs", {
            "slug": args.project,
            "action": "apply",
            "function": args.function,
            "repair": args.repair,
            "revision": preview["revision"],
            "image": preview["image"],
            "end": end,
            "entry": entry,
            "note": note,
        }, "Boundary repair")
        return 0
    except SystemExit as stop:
        print(stop, file=sys.stderr)
        return 1


def shortcut(args) -> int:
    from .launcher import install_launcher

    print(install_launcher())
    return 0


DEEP_PASS_POLL_SECONDS = 60.0
DEEP_PASS_ROTATION = "deep-pass-rotation.json"
# How often --until starts a project's pass again after it vanished unfinished (state idle, not done): the app
# restarted, which leaves interrupted passes stopped (deep_sweep.resume). A night's first project lost its pass to an
# in-place restart for new code after 90 minutes.
DEEP_PASS_RESTARTS = 3  # --rotate: the projects that have had their turn this round
DEEP_PASS_PROGRESS_SECONDS = 300.0  # --next-after: how often the pass's progress is read (the full status, not the poll's)


def _open_functions(project: dict) -> int:
    """How many of a project's functions are still open, from its sidebar summary (/api/projects)."""
    count = lambda key: project.get(key) if isinstance(project.get(key), int) else 0  # noqa: E731
    return max(0, count("functions") - count("matched") - count("set_aside") - count("not_c"))


def _deep_pass_candidates(projects: list[dict], skip_working: bool) -> list[dict]:
    """The projects a scheduled deep pass may pick: readable, some function still open, no deep search running on
    it already, and (--skip-working) no helper agents at work on it."""
    return [p for p in projects if p.get("slug") and not p.get("broken") and not p.get("progress_error")
            and _open_functions(p) > 0 and not p.get("deep_permuter") and not (skip_working and p.get("working"))]


def _until(clock: str, now: float | None = None) -> float:
    """The next time the wall clock reads HH:MM (today, or tomorrow once it has passed), as a timestamp."""
    import datetime
    try:
        hour, minute = (int(part) for part in clock.split(":"))
        target = datetime.time(hour, minute)
    except ValueError:
        raise SystemExit(f"--until takes a time of day as HH:MM, not {clock!r}") from None
    start = datetime.datetime.fromtimestamp(time.time() if now is None else now)
    end = start.replace(hour=target.hour, minute=target.minute, second=0, microsecond=0)
    if end <= start:
        end += datetime.timedelta(days=1)
    return end.timestamp()


def deep_pass_cmd(args) -> int:
    """The project's deep pass (the Deep Permuter panel's Run deep pass) from the command line: start it, stop it, or
    say how it goes. A scheduled job (tools/decomp-nightly-deep-pass.sh, launchd or cron) starts it on a --random
    project and, with --until, waits and stops it at that time. The pass is the running app's work, under its
    compile pool and jobs, so the app must be running (`decomp serve` for no window; tools/decomp-ramdisk.sh serve
    for compiler scratch in RAM)."""
    import random
    import urllib.parse
    running = _running_app()
    startup = time.monotonic() + (getattr(args, "wait", 0) or 0)
    while running is None and time.monotonic() < startup:  # --wait: an app still starting may not have written server.json yet
        time.sleep(1)
        running = _running_app(0)
    if running is None:
        print(f"{edition.NAME} isn't running for {home_dir()}: start it (`decomp serve`) first", file=sys.stderr)
        return 1

    def status(slug):
        return _ask(running, "/api/permuter/pass?" + urllib.parse.urlencode({"slug": slug, "view": "control"}))

    def line(slug, state):
        progress = state.get("progress") or {}
        detail = ", ".join(f"{k} {v}" for k, v in progress.items() if isinstance(v, (int, float, str)) and v != "")
        return f"{slug}: {state.get('state', 'idle')}" + (f" ({detail})" if detail else "") + (
            f"; error: {state['error']}" if state.get("error") else "")

    try:
        if args.action == "status":
            slugs = [args.project] if args.project else [p["slug"] for p in _ask(running, "/api/projects", timeout=120)
                                                         if p.get("deep_permuter")]
            for slug in slugs:
                print(line(slug, status(slug)))
            if not slugs:
                print("no deep search is running")
            return 0
        if args.action == "stop":
            slugs = [args.project] if args.project else [p["slug"] for p in _ask(running, "/api/projects")
                                                         if p.get("deep_permuter")]
            for slug in slugs:
                _ask(running, "/api/permuter/pass", {"slug": slug, "action": "stop"})
                print(f"stopped the deep pass on {slug}")
            if not slugs:
                print("no deep pass is running")
            return 0
        # start
        if args.random == bool(args.project):
            raise SystemExit("Name one project, or pass --random to let decomp pick one.")
        if args.next_after and not (args.random and args.until):
            raise SystemExit("--next-after moves to another random project: use it with --random and --until.")
        visited: set[str] = set()
        if args.rotate and not args.random:
            raise SystemExit("--rotate chooses among random projects: use it with --random.")
        rotation_file = home_dir() / ".decomp" / DEEP_PASS_ROTATION

        def rotation() -> dict:
            try:
                data = json.loads(rotation_file.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                return {"round": 1, "visited": []}
            ok = isinstance(data, dict) and isinstance(data.get("visited"), list) and isinstance(data.get("round"), int)
            return data if ok else {"round": 1, "visited": []}

        def save_rotation(data):
            temporary = rotation_file.with_suffix(".tmp")
            temporary.write_text(json.dumps(data, indent=1), encoding="utf-8")
            temporary.replace(rotation_file)

        def remember(slug):
            """--rotate: note that the project has had its turn this round (kept across runs, in the home)."""
            data = rotation()
            if slug not in data["visited"]:
                save_rotation(data | {"visited": [*data["visited"], slug]})

        def pick():
            """A random project the pass hasn't visited this run, or None when none is left. With --rotate, one that
            hasn't had its turn this round either; once every project has, a new round begins."""
            candidates = [p for p in _deep_pass_candidates(_ask(running, "/api/projects", timeout=120), args.skip_working)
                          if p["slug"] not in visited]
            if not candidates:
                return None
            note = ""
            if args.rotate:
                data = rotation()
                fresh = [p for p in candidates if p["slug"] not in data["visited"]]
                if not fresh:
                    data = {"round": data["round"] + 1, "visited": []}
                    save_rotation(data)
                    print(f"every project has had its turn: starting round {data['round']}")
                    fresh = candidates
                candidates = fresh
                note = f" not yet visited in round {data['round']}"
            chosen = random.choice(candidates)
            print(f"{time.strftime('%H:%M')} picked {chosen['slug']} ({chosen.get('title') or chosen['slug']}, "
                  f"{_open_functions(chosen)} open) of {len(candidates)} projects{note}")
            return chosen["slug"]

        restarts: dict[str, int] = {}

        def begin(slug):
            visited.add(slug)
            if args.rotate:
                remember(slug)
            body = {"slug": slug, "action": "start", "repeat": args.repeat}
            if args.threads is not None:
                body["threads"] = args.threads
            if args.maximum_throughput:
                body["maximum_throughput"] = True
            _ask(running, "/api/permuter/pass", body, timeout=120)
            print(f"started the deep pass on {slug}")

        def progress(slug):
            """What changes while the pass gets somewhere: the project's open functions (fewer as they match), its
            finished searches, and its improved functions' scores."""
            state = _ask(running, "/api/permuter/pass?" + urllib.parse.urlencode({"slug": slug}), timeout=120)
            improvements = state.get("improvements") or []
            return (state.get("total"), state.get("completed"), len(improvements),
                    sum(i.get("new_score") or 0 for i in improvements))

        slug = args.project
        if args.random and (slug := pick()) is None:
            raise SystemExit("No project has open functions and no deep search running: nothing to start.")
        deadline = _until(args.until) if args.until else None
        begin(slug)
        if deadline is None:
            return 0
        print(f"stopping it at {time.strftime('%Y-%m-%d %H:%M', time.localtime(deadline))}"
              + (f"; moving to another project after {args.next_after:g} minutes without progress" if args.next_after else ""))
        stall_seconds = args.next_after * 60
        last_seen = progress(slug) if stall_seconds else None
        last_change = checked = time.time()

        def move_on(reason):
            """Stop the pass here and start one on another random project; False when none is left."""
            nonlocal slug, last_seen, last_change, checked
            _ask(running, "/api/permuter/pass", {"slug": slug, "action": "stop"})
            print(f"{time.strftime('%H:%M')} stopped the deep pass on {slug}: {reason}")
            if (following := pick()) is None:
                print("no other project is left to search")
                return False
            slug = following
            begin(slug)
            last_seen, last_change = progress(slug), time.time()
            checked = last_change
            return True

        while (left := deadline - time.time()) > 0:
            time.sleep(min(DEEP_PASS_POLL_SECONDS, left))
            try:
                state = status(slug)
                if stall_seconds and state.get("state") == "running" and time.time() - checked >= DEEP_PASS_PROGRESS_SECONDS:
                    checked = time.time()
                    if (seen := progress(slug)) != last_seen:
                        last_seen, last_change = seen, checked
                    elif checked - last_change >= stall_seconds:
                        if not move_on(f"no progress for {args.next_after:g} minutes"):
                            return 0
                        continue
            except SystemExit as e:  # a busy app can answer late: keep waiting while it still listens
                if not _listening(running["port"]):
                    raise SystemExit(f"{edition.NAME} stopped while the deep pass ran") from None
                print(e, file=sys.stderr)
                running = _running_app(0) or running  # (a restarted app may have written a new secret)
                continue
            if state.get("state") == "idle" and restarts.get(slug, 0) < DEEP_PASS_RESTARTS:
                # Idle, not done: the app no longer knows the pass, which a restart does (a finished one says done).
                restarts[slug] = restarts.get(slug, 0) + 1
                print(f"{time.strftime('%H:%M')} the deep pass on {slug} stopped without finishing (the app restarted?): "
                      f"starting it again ({restarts[slug]} of {DEEP_PASS_RESTARTS})")
                begin(slug)
                if stall_seconds:
                    last_seen, last_change = progress(slug), time.time()
                    checked = last_change
                continue
            if state.get("state") not in ("running", None):
                print(line(slug, state))
                # An error is one project's trouble (a night's first pass failed at once on shared metadata still being
                # prepared, and the run ended with ten hours left): move on like a pass that ended.
                if args.next_after and state.get("state") in ("done", "idle", "error"):
                    if not move_on("its pass failed" if state.get("state") == "error" else "its pass ended"):
                        return 0
                    continue
                return 0 if state.get("state") in ("done", "cancelled", "idle") else 1
        _ask(running, "/api/permuter/pass", {"slug": slug, "action": "stop"})
        print(f"stopped the deep pass on {slug} at {args.until}; verified improvements are saved")
        return 0
    except SystemExit as stop_:
        print(stop_, file=sys.stderr)
        return 1


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="decomp", description="decompdecomp: AI agents decompile the games you own, byte for byte")
    ap.add_argument("--port", type=int, default=edition.FIRST_PORT, help=argparse.SUPPRESS)
    # what 1.0.2 and older pass when they restart into an update: refusing it would end the app mid-update
    ap.add_argument("--no-browser", action="store_true", help=argparse.SUPPRESS)
    sub = ap.add_subparsers(dest="cmd")
    serve = sub.add_parser("serve", help="run a localhost webserver without a window or tray")
    serve.add_argument("--port", type=int, default=argparse.SUPPRESS, help=f"localhost port (default: {edition.FIRST_PORT})")
    sub.add_parser("setup", help="install the compilers and tools this computer needs")
    sub.add_parser("stop", help="quit the running app (and every helper it started)")
    dg = sub.add_parser("diagnostics", help="zip the recent logs for a bug report (works when the app crashed or hangs)")
    dg.add_argument("--no-open", action="store_true", help="don't show the zip in the file manager")
    sub.add_parser("shortcut", help="add decompdecomp to your apps menu")
    im = sub.add_parser("import", help="make a project of a game you own (the running app imports it)")
    im.add_argument("path", help="the game: a ROM, a disc image, or a PC game's folder")
    im.add_argument("--name", help="the project's name (default: the file's)")
    im.add_argument("--toolchain", help="the compiler to start with (default: the app finds it)")
    im.add_argument("--yes", action="store_true", help="confirm it's your own legally obtained copy without asking")
    im.add_argument("--no-wait", action="store_true", help="start the import and return (the app shows its progress)")
    ag = sub.add_parser("agents", help="list, start or restart the running app's helpers on a project")
    ag_sub = ag.add_subparsers(dest="action", required=True)
    ag_list = ag_sub.add_parser("list", help="the project's helpers: id, state, agent, model, why")
    ag_list.add_argument("project", help="the project's slug")
    ag_start = ag_sub.add_parser("start", help="start new helpers, as Start agents does")
    ag_start.add_argument("project", help="the project's slug")
    ag_start.add_argument("--agent", default="claude", help="the agent's kind (claude, codex, opencode, ...; default claude)")
    ag_start.add_argument("--model", default="", help="its model, as the window lists it (e.g. haiku); default the agent's own")
    ag_start.add_argument("--count", type=int, default=1, help="how many (default 1)")
    ag_restart = ag_sub.add_parser("restart", help="start stopped or paused helpers again")
    ag_restart.add_argument("project", help="the project's slug")
    ag_restart.add_argument("ids", nargs="*", help="the helpers' ids (default: every stopped or paused one)")
    ag_restart.add_argument("--paused", action="store_true", help="only paused ones, not ones stopped by hand")
    co = sub.add_parser("commit", help="commit a project's saved progress to its save repository (the running app does it)")
    co.add_argument("project", help="the project's slug")
    co.add_argument("--push", action="store_true", help="push to its origin after committing")
    pu = sub.add_parser("push", help="push a project's save repository to its origin (the running app does it)")
    pu.add_argument("project", help="the project's slug")
    pl = sub.add_parser("pull", help="check what a project's save repository would pull from its origin (the running app does it)")
    pl.add_argument("project", help="the project's slug")
    pl.add_argument("--yes", action="store_true", help="pull it, merging it with local commits when there are any")
    sy = sub.add_parser("sync", help="add a project's verified matches to its rebuildable repository's build now (the running app does it)")
    sy.add_argument("project", help="the project's slug")
    sy.add_argument("--folder", default="", help="the repository checkout (default: automatic commits', else the last sync's)")
    sy.add_argument("--push", action="store_true", help="push the repository and its ByteMatch report afterwards")
    ri = sub.add_parser("reimport", help="split a project's game again and keep its matches (the running app does it)")
    ri.add_argument("project", help="the project's slug")
    ri.add_argument("--game", default="", help="the game file to reimport (default: the original saved in the project's folder)")
    ac = sub.add_parser("auto-commit", help="turn a project's automatic match commits on or off (the running app does it)")
    ac.add_argument("project", help="the project's slug")
    ac.add_argument("--folder", default="", help="the Git checkout to commit matches into")
    ac.add_argument("--off", action="store_true", help="turn them off (matches still waiting to commit are cancelled)")
    rm = sub.add_parser("room", help="stop a room a project joined without leaving it, or start it again (the running app does it)")
    rm.add_argument("action", choices=("stop", "start"))
    rm.add_argument("project", help="the project's slug")
    sa = sub.add_parser("set-aside", help="set a function aside as assembly (or --reopen it) on the running app")
    sa.add_argument("project", help="the project's slug")
    sa.add_argument("function", help="the function's name")
    sa.add_argument("--why", default="", help="reason to record on the function")
    sa.add_argument("--library", action="store_true", help="mark as SDK/library assembly rather than game code")
    sa.add_argument("--reopen", action="store_true", help="reopen a set-aside function instead")
    bd = sub.add_parser("boundary", help="preview and apply a guarded function boundary repair on the running app")
    bd.add_argument("project", help="the project's slug")
    bd.add_argument("function", help="the function's name")
    bd.add_argument("repair", choices=("extend_start", "adjust", "delay_slot", "join_previous", "trim_start", "split_end", "split_gap", "padding", "data", "keep"),
                    help="boundary repair action")
    bd.add_argument("--start", default="", help="new hex start address (for extend_start)")
    bd.add_argument("--end", default="", help="new exclusive hex end address (for adjust, trim_start, split_end, split_gap)")
    bd.add_argument("--entry", default="", help="next function hex entry address (for split_gap, or alias for --start)")
    bd.add_argument("--note", default="", help="evidence note recorded in repair history")
    bd.add_argument("--dry-run", action="store_true", help="preview only; do not apply")
    wk = sub.add_parser("work", help="list or stop the running app's Background work (the sidebar's Background work view)")
    wk.add_argument("action", choices=("list", "stop"))
    wk.add_argument("--kind", default="", help="only rows of this kind (permuter, purpose, job, drafter, twins, agent, ...)")
    wk.add_argument("--project", default="", help="only this project's rows (its slug)")
    wk.add_argument("--match", default="", help="only rows whose title or detail contains this text")
    wk.add_argument("--deep", action="store_true", help="only Deep Permuter searches: background permuters and permutation, offload jobs")
    wk.add_argument("--dry-run", action="store_true", help="with stop: say what it would stop")
    dp = sub.add_parser("deep-pass", help="start, stop or check a project's deep pass (the running app does it)")
    dp_sub = dp.add_subparsers(dest="action", required=True)
    dp_start = dp_sub.add_parser("start", help="start the deep pass, as Run deep pass does")
    dp_start.add_argument("project", nargs="?", default="", help="the project's slug (or --random)")
    dp_start.add_argument("--random", action="store_true", help="pick a project with open functions at random")
    dp_start.add_argument("--skip-working", action="store_true", help="with --random: skip projects helper agents work on")
    dp_start.add_argument("--until", default="", metavar="HH:MM",
                          help="wait, and stop the pass when the clock reads this (the next time it does)")
    dp_start.add_argument("--wait", type=float, default=0, metavar="SECONDS",
                          help="wait this long for an app that is still starting to answer (default 30 s)")
    dp_start.add_argument("--next-after", type=float, default=0, metavar="MINUTES",
                          help="with --random and --until: when the pass makes no progress for this long (no match, no "
                               "better score, no search finished), or ends, move on to another random project")
    dp_start.add_argument("--rotate", action="store_true",
                          help="with --random: pick only projects that haven't had a turn this round, across runs; once "
                               "every project has, start a new round (kept in the home's .decomp/" + DEEP_PASS_ROTATION + ")")
    dp_start.add_argument("--repeat", action="store_true", help="search functions an earlier pass already finished again")
    dp_start.add_argument("--threads", type=int, help="functions searched at once (default: automatic)")
    dp_start.add_argument("--maximum-throughput", action="store_true", help="use every core for the pass")
    dp_stop = dp_sub.add_parser("stop", help="stop the deep pass (default: on every project running one)")
    dp_stop.add_argument("project", nargs="?", default="", help="the project's slug")
    dp_status = dp_sub.add_parser("status", help="say whether a project's deep pass runs, and how far it is "
                                                 "(default: every project with a deep search running); 1 when the app isn't running")
    dp_status.add_argument("project", nargs="?", default="", help="the project's slug")
    up = sub.add_parser("update", help="install the newest decompdecomp (the running app restarts into it)")
    up.add_argument("--check", action="store_true", help="only say whether there is one")
    he = sub.add_parser("hosted-export", help="write a project as a small hosted file, for decomp-mcp-gateway hosted serve")
    he.add_argument("slug", help="the project's slug")
    he.add_argument("dir", help="the hosted server's folder (writes DIR/projects/SLUG.sqlite3; again to update it)")
    hp = sub.add_parser("hosted-publish", help="upload a project to a hosted server (an admin's token)")
    hp.add_argument("slug", help="the project's slug")
    hp.add_argument("--server", required=True, help="the hosted server's address, https://...")
    hp.add_argument("--token", default=os.environ.get("DECOMP_HOSTED_TOKEN", ""),
                    help="an admin's token on that server (or DECOMP_HOSTED_TOKEN)")
    jw = sub.add_parser("judge-worker", help=argparse.SUPPRESS)  # a verifier's judge (hosted_judge.py)
    jw.add_argument("--packs", help="judge from the verification packs in this folder (hosted_pack.py)")
    jw.add_argument("--cache", help="where to build their scratch projects (default: PACKS/.judge-cache)")
    sub.add_parser("offload-worker", help="serve Deep Permuter searches over HTTP, for rented CPU (docs/PERMUTER_OFFLOAD.md)",
                        add_help=False)
    hl = sub.add_parser("hosted-link", help="take verified matches from a hosted server into a project")
    hl.add_argument("slug", help="the project's slug here")
    hl.add_argument("--server", help="the hosted server's address, https://...")
    hl.add_argument("--token", default=os.environ.get("DECOMP_VERIFIER_TOKEN", ""),
                    help="a verifier's token on that server (or DECOMP_VERIFIER_TOKEN)")
    hl.add_argument("--remote", help="the project's slug on the server (default: the same)")
    hl.add_argument("--remove", action="store_true", help="stop taking matches from it")
    lp = sub.add_parser("lend-pair", help="pair with another of your computers so it can lend its idle processors")
    lp.add_argument("--server", help="the host's address, http://name:port")
    lp.add_argument("--code", help="the one-time code the host shows")
    lp.add_argument("--name", help="what the host calls this computer (default: its host name)")
    lp.add_argument("--list", action="store_true", help="show the hosts this computer is paired with")
    lp.add_argument("--remove", metavar="SERVER", help="forget a pairing")
    ii = sub.add_parser("install-info", help=argparse.SUPPRESS)  # the installers: where updates come from
    ii.add_argument("--channel", choices=["release", "branch"], default="release")
    ii.add_argument("--branch", default="")
    ii.add_argument("--commit", default="")
    ii.add_argument("--repo", default="RetroReversing/decompdecomp")
    given = sys.argv[1:] if argv is None else argv
    if given[:1] == ["offload-worker"]:  # its own options, and its own --help
        from ..offload_worker import main as worker
        return worker(given[1:])
    args = ap.parse_args(argv)
    __import__("decompnet").utf8_output()
    from .. import limits
    limits.raise_open_file_limit()
    limits.no_core_dumps()
    return {"setup": setup, "stop": stop, "diagnostics": diagnostics_cmd, "shortcut": shortcut, "update": update_cmd, "import": import_cmd,
            "agents": agents_cmd, "commit": repository_cmd, "push": repository_cmd,
            "pull": pull_cmd, "sync": sync_cmd, "reimport": reimport_cmd, "auto-commit": auto_commit_cmd, "room": room_cmd,
            "set-aside": set_aside_cmd, "boundary": boundary_cmd, "deep-pass": deep_pass_cmd, "work": work_cmd,
            "install-info": install_info, "hosted-export": hosted_export,
            "judge-worker": judge_worker, "hosted-link": hosted_link,
            "hosted-publish": hosted_publish, "lend-pair": lend_pair}.get(args.cmd, run)(args)


if __name__ == "__main__":
    sys.exit(main())
