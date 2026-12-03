"""The local decompdecomp server: the GUI, its API, and the MCP endpoint agents connect to.

It listens on 127.0.0.1 only. The GUI answers only the app's own window, whose user agent carries the per-launch
secret (window.py); managed and manual agents need their own project-scoped bearer token. Host headers are checked
on every request, so web pages can't reach it through DNS rebinding. The one other client is a browser that paired
with `decomp serve` (sessions.py), which passes its own sessions to build(): it may come through its SSH tunnel's own
port, but still only as 127.0.0.1 or localhost.

build() sets up what the routes share (the engine, helper agents, jobs, settings, the request checks) and hands it to
the modules in routes/, one per part of the app; what they share beyond that is in support.py.
"""

from __future__ import annotations

import os
import secrets
import threading
import time
from collections.abc import Callable
from pathlib import Path

import anyio
from mcp.server.mcpserver import Context
from mcp.server.transport_security import TransportSecuritySettings
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from .. import agents as kinds
from .. import compiler, hostenv, wine
from ..network import NetworkError
from . import agents, collab, routes, saves, sessions, tools, updates, window
from .engine import RomNetwork
from .routes import forks, life, pages, projects, rooms, setup, state
from .support import Jobs, Settings, session_options

START_PAUSE_SECONDS = 0.02  # between projects in the console work at start (consoles_start)


def build(net: RomNetwork, home: Path, port: int, secret: str, pair: sessions.Sessions | None = None,
          on_exit: Callable[[], None] | None = None, on_stay: Callable[[], None] | None = None):
    """`pair`: `decomp serve`'s browser sessions. The app with its own window passes nothing, and never accepts one.
    `on_exit`: run first when the process is about to end or restart (`decomp serve` gives its terminal back);
    `on_stay`: run when an update's restart failed after that, and the process goes on."""
    mcp_url = f"http://127.0.0.1:{port}/mcp"
    build_id = (updates.installed().get("commit") or "")[:12]  # a branch install: the commit it came from
    manager = agents.Manager(net, home, mcp_url)
    jobs = Jobs(home / "logs" / "decomp.log")

    def busy() -> bool:
        return bool(manager.running()) or any(j["state"] == "running" for j in jobs.jobs.values())

    def window_ended():
        """The window ended without the app asking (the page found nothing working, or it crashed): quit, unless
        helpers or a job are working; they carry on, and the tray icon or `decomp` opens the window again.

        WebView2's browser process dying isn't the user closing the window (#154: it dies on a copy of a big disc
        image): a new window opens and the app keeps everything it was doing. One that keeps dying is a crash loop
        no window can fix, so then the app stays up without one, and the log and a desktop message say so."""
        if window.WINDOW.exit_code == window.BROWSER_FAILED:
            if window.WINDOW.reopen_after_browser_failure():
                jobs.logger.warning("the window's browser died; a new window opened (#154)")
            else:
                jobs.logger.error("the window's browser keeps dying; not opening another (see #154)")
                window.tell_desktop("decompdecomp's window keeps crashing",
                                    "The window's browser engine (WebView2) died again and again, so decompdecomp "
                                    "left it closed. Your projects and agents keep running; the tray icon or "
                                    "`decomp` opens a window again.")
            return
        if busy():
            jobs.logger.info("window closed; helpers or a job keep working in the background")
            return
        jobs.logger.info("window closed; quitting")
        quit_app()

    def quit_app() -> None:
        """Quit means quit: the window, every helper with everything it started, then the server."""
        if on_exit is not None:
            on_exit()
        window.close_app()
        manager.shutdown()
        flush_progress()
        wine.stop()  # (its wine server would otherwise stay up to 10 minutes after the last compile)
        os._exit(0)

    def flush_progress() -> None:
        """Try every final save and leave a clear log entry when the user's progress folder is blocked."""
        try:
            for slug, error in net.progress.flush().items():
                jobs.logger.error("could not save %s before exit: %s", slug, error)
        except Exception:  # shutdown must continue even if the progress store itself is damaged
            jobs.logger.exception("could not flush progress before exit")
    window.WINDOW = window.Window(home, f"http://127.0.0.1:{port}/", secret, window_ended)
    settings = Settings(home / "settings.json")
    if hostenv.in_old_windows_install() and (settings.data.get("auto_update") or settings.data.get("check_updates", True)):
        # updated here from 1.0.2 on Windows: the way back is 1.0.2, which shares these settings and mustn't update
        # itself into this version again (README: Coming from an older version)
        settings.data.update(auto_update=False, check_updates=False)
        settings.save()
    net.auto_compiler = bool(settings.data.get("auto_compiler"))
    compiler.configure_work_dir(settings.data.get("compile_dir", ""), settings.data.get("compile_dir_required"))
    where = compiler.work_dir_status()  # (in the log at every start: the TUI's log pane shows it too)
    if where["problem"]:
        jobs.logger.warning("compile folder: %s%s", where["problem"],
                            ": compiles stop until it's fixed (Settings, Compile folder)" if where["stopped"]
                            else ": compiles use the system's temp folder meanwhile")
    else:
        jobs.logger.info("compiles work in %s (%s)", where["folder"], where["source"])

    def compiles_stopped(slug: str, why: str) -> None:
        """The compile folder the user requires can't be used (compiler.WorkDirProblem): the project's helpers stop,
        with the reason on their cards, rather than spend tokens on compiles that can't run. The home page says it
        too (/api/state's compile_dir). They're started again by the user once the folder is back."""
        for s in list(manager.sessions.values()):
            if s.slug == slug and s.state in agents.LIVE:
                s.why = f"stopped: compiles can't run, {why} (Settings, Compile folder)"
                manager.stop(s.id, by=agents.BY_ITSELF)
                jobs.logger.warning("helper %s on %s stopped: compiles can't run, %s", s.id, slug, why)
    net.on_compiles_stopped = compiles_stopped
    manager.budget = lambda: float(settings.data.get("budget_usd") or 0)
    allowed_hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}

    from . import manual_mcp

    def project_for(agent_id):
        return manager.project_of(agent_id) or manual_mcp.project_for(net, settings, agent_id)

    def agent_of(ctx: Context):
        headers = ctx.headers or {}
        auth = headers.get("authorization") or headers.get("Authorization") or ""
        agent = net.authenticate(auth.removeprefix("Bearer ").strip() or None)
        slug = project_for(agent.id)
        if not slug:
            raise NetworkError("This MCP connection is no longer assigned to a project. Create a connection in Agents & models.")
        return agent, slug

    threading.Thread(target=collab.local_addresses, daemon=True).start()  # `tailscale status` can take seconds
    # rooms this computer belongs to reconnect (members keep their place; their agents wait while the host is away)
    net.restore_links()

    def consoles_start() -> None:  # what each console does for its projects at start (Console.on_start)

        # the most recently used first, with a breath between projects: with hundreds of games, the ones the user
        # opens first are ready first, and this never stands in the way of their work
        for n, row in enumerate(net.store.all(
                "SELECT p.id, p.slug, p.root, p.config FROM projects p ORDER BY (SELECT MAX(created_at) FROM events e "
                "WHERE e.project_id=p.id) DESC, p.id DESC")):
            if n:
                time.sleep(START_PAUSE_SECONDS)
            try:
                if net.project_missing(row):
                    continue  # its folder is gone: only its records are left, and those are removed, not set up
                # #260: after a restart no check is being weighed, so one saved as "checking" waits instead of spinning
                net.rangechecks.normalise(row["slug"])
                net.filecompilers.normalise(row["slug"])
                if net.is_rom(row):
                    net.rangechecks.reopen(row["slug"])
                net.console(row).on_start(net, row["slug"], log=jobs.logger.info)
            except Exception:  # never stands between the user and the app
                jobs.logger.exception("%s's console work at start failed", row["slug"])
    threading.Thread(target=consoles_start, daemon=True, name="consoles-start").start()
    saves.Autosave(net).start()  # follow work and contributions in each ROM project's authoritative progress folder

    def options_now(kind: str, options: dict) -> dict | None:
        """A resumed helper's options as they are now: an API helper's endpoint as saved, with its key (None: the
        endpoint was removed since). A model it was started on stays: the endpoint's default would record its costs
        against another model."""
        if options.get("account_id"):
            try:
                return options | settings.account_options(kind, str(options["account_id"]))
            except ValueError:
                return None
        if not kinds.get(kind).uses_endpoints:
            return options
        saved = settings.endpoint(str(options.get("endpoint") or "")) if options.get("endpoint") else (
            next((e for e in settings.endpoints() if e["base_url"] == options.get("base_url")), None))
        if saved is None and options.get("endpoint"):
            return None
        now = options | (session_options(saved) if saved is not None else {})
        if options.get("picked_model"):
            now["model"] = str(options["picked_model"])
        return now
    manager.options_now = options_now
    manager.resume()  # helpers that were working when the app last stopped carry on (their records say which)

    mcp = tools.build_mcp(net, agent_of)

    async def personalized_instructions(ctx, call_next):
        result = await call_next(ctx)
        if ctx.method not in {'initialize', 'server/discover'}:
            return result
        auth = (getattr(ctx.request, 'headers', None) or {}).get('authorization', '')
        try:
            agent = net.authenticate(auth.removeprefix('Bearer ').strip() or None)
            slug = project_for(agent.id)
            if slug:
                instructions = manager.instructions_for(agent, slug)
                return ({**result, 'instructions': instructions} if isinstance(result, dict)
                        else result.model_copy(update={'instructions': instructions}))
        except NetworkError:
            pass
        return result

    mcp._lowlevel_server.middleware.append(personalized_instructions)

    # Each helper sees only the work tools for its project's kind (fewer tool definitions in every request, nothing
    # it shouldn't call).
    from mcp_types import ListToolsResult, PaginatedRequestParams

    async def scoped_tools(ctx, params):
        everything = await mcp.list_tools()
        auth = (getattr(ctx.request, "headers", None) or {}).get("authorization", "")
        try:
            agent = net.authenticate(auth.removeprefix("Bearer ").strip() or None)
        except NetworkError:
            return ListToolsResult(tools=[])
        slug = project_for(agent.id)
        if not slug:
            return ListToolsResult(tools=[])
        keep = set(tools.project_tools(net, slug, agent))
        return ListToolsResult(tools=[t for t in everything if t.name in keep])

    mcp._lowlevel_server.add_request_handler("tools/list", PaginatedRequestParams, scoped_tools)

    def guard(request: Request, write: bool = False) -> Response | None:
        # a browser that paired with `decomp serve` reads like the window, through its tunnel's own port
        # (sessions.py); writes still need the header below
        paired = pair is not None and pair.paired(request)
        if not paired and request.headers.get("host") not in allowed_hosts:
            return JSONResponse({"error": "bad host"}, status_code=403)
        if not paired and not secrets.compare_digest(window.request_token(request), secret):
            return JSONResponse({"error": "decompdecomp only answers its own window: open it with `decomp`"},
                                status_code=401)
        if write and request.headers.get("x-decomp") != "1":
            return JSONResponse({"error": "missing header"}, status_code=403)
        return None

    async def body(request: Request) -> dict:
        try:
            data = await request.json()
            return data if isinstance(data, dict) else {}
        except ValueError:
            return {}

    gui_limiter = anyio.CapacityLimiter(50)

    async def call(fn, *args):
        return await anyio.to_thread.run_sync(fn, *args, limiter=gui_limiter)

    def fail(e: Exception, code: int = 400) -> JSONResponse:
        return JSONResponse({"error": str(e)}, status_code=code)

    def before_restart() -> None:  # helpers stop now and resume in the new version; the window closes with the process
        if on_exit is not None:
            on_exit()
        manager.shutdown()
        flush_progress()

    # the app's parts add their routes (routes/__init__.py says which is where); forks come after state and projects,
    # whose autopilot and with_project they use
    updater = updates.Updater(before_restart, port, secret, serve=pair is not None, restart_failed=on_stay)
    app = routes.App(net, mcp, home, port, secret, mcp_url, build_id, manager, jobs, settings, allowed_hosts,
                     guard, body, call, fail, updater=updater, busy=busy, quit_app=quit_app, sessions=pair)
    for part in (pages, state, projects, forks, setup, life, rooms):
        part.register(app)

    security = TransportSecuritySettings(enable_dns_rebinding_protection=True, allowed_hosts=sorted(allowed_hosts),
                                         allowed_origins=[f"http://{h}" for h in sorted(allowed_hosts)])
    return mcp, manager, security, quit_app
