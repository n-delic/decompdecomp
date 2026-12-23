"""The local decompdecomp server: the GUI, its API, and the MCP endpoint agents connect to.

It listens on 127.0.0.1 only. The GUI answers only the app's own window, whose user agent carries the per-launch
secret (window.py), or an authenticated browser session in opt-in `decomp serve` mode; managed and manual agents need their own project-scoped bearer token. Host headers are checked on every request, so web
pages can't reach it through DNS rebinding.

build() sets up what the routes share (the engine, helper agents, jobs, settings, the request checks) and hands it to
the modules in routes/, one per part of the app; what they share beyond that is in support.py.
"""

from __future__ import annotations

import json
import os
import secrets
import threading
import time
from pathlib import Path

import anyio
from mcp.server.mcpserver import Context
from mcp.server.transport_security import TransportSecuritySettings
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from .. import agents as kinds
from .. import hostenv, wine
from ..network import NetworkError
from ..read_cache import ReadPending
from . import (
    agent_shutdown,  # noqa: F401  # imported now, not at quit: an AppImage's files can be gone by then
    agents,
    collab,
    library_skew,  # noqa: F401  (noting the library versions at startup is its import's job)
    maintenance,
    progress,
    routes,
    saves,
    tool_policy,
    tools,
    updates,
    window,
    workers,
)
from .engine import RomNetwork
from .routes import (
    browser_bridge,
    data_directories,
    forks,
    lend,
    life,
    pages,
    projects,
    public_progress,
    repair_feedback,
    repository_sync,
    rooms,
    setup,
    state,
)
from .shutdown_progress import RUNTIME_STOP_SECONDS, SHUTDOWN_SECONDS, exit_after, terminal_note
from .shutdown_progress import Progress as ShutdownProgress
from .support import Jobs, Settings, session_options

# A quit or SIGTERM that started ends the process by then, whatever hangs (quit_app).
QUIT_DEADLINE_SECONDS = SHUTDOWN_SECONDS + RUNTIME_STOP_SECONDS + 5


def build(net: RomNetwork, home: Path, port: int, secret: str, *, headless: bool = False, mcp_url: str | None = None,
          reader=None, gateway=None, on_exit=None, on_stay=None):
    """`on_exit`: run first when the process is about to end or restart (`decomp serve` gives its terminal back from
    its TUI, tui.release); `on_stay`: run when an update's restart failed after that, and the process goes on."""
    from .startup_steps import begin, end
    begin("Preparing the helpers, jobs and queues")
    from .permuter_worker import PermuterWorker
    from .remote_judge import LocalVerifiers
    net.local_verifiers = LocalVerifiers(home)
    from .lend import Lend
    net.lend = Lend(home)
    net.permuter = PermuterWorker(net)
    # Agents' function briefs and compile_and_diff calls, run in processes of their own (tool_workers.py). After the
    # gateway's compile-slot broker is attached (cli.py), so their compiles share the app's slots.
    if not getattr(net, "tool_workers", None):
        from . import tool_workers
        net.tool_workers = tool_workers.Pool(net) if tool_workers.size() else None
    # The helpers' address: the MCP gateway's when it runs (app/mcp_gateway.py), else this server's own /mcp.
    mcp_url = mcp_url or f"http://127.0.0.1:{port}/mcp"
    from . import build_info
    build_id = (build_info.commit() or updates.installed().get("commit") or "")[:12]  # a branch install: the commit it came from
    manager = agents.Manager(net, home, mcp_url)
    jobs = Jobs(home / "logs" / "decomp.log")
    from . import error_reports
    reporter = error_reports.install(home, build_id)
    from .startup import StartupQueue
    startup = net.startup = StartupQueue(jobs.logger)
    from .project_activity import Activity
    net.project_activity = Activity(manager, jobs, net=net)
    from .deep_sweep import Sweeps
    net.deep_sweeps = Sweeps(net, jobs)
    from .source_queue import Queue
    net.source_queue = Queue(net, jobs)

    def busy() -> bool:
        return bool(getattr(jobs, "source_update_pending", False)) or bool(manager.running()) or any(j["state"] == "running" for j in jobs.jobs.values())

    def window_ended():
        """The window ended without the app asking (the page found nothing working, or it crashed): quit, unless
        helpers or a job are working; they carry on, and the tray icon or `decomp` opens the window again."""
        if busy():
            terminal_note("Window closed; workers and tasks keep running in the background. Reopen decompdecomp to return.",jobs.logger,prefix="decompdecomp")
            return
        jobs.logger.info("window closed; quitting")
        quit_app()

    def stop_workers(status, *, close_window=False):
        deadline=time.monotonic()+SHUTDOWN_SECONDS
        # No persistence or mutex acquisition may precede these cancellation signals.
        net.shutting_down=True
        jobs.shutdown()
        from . import purpose_work
        purpose_work.shutdown()
        status.step('Signalling all agent processes',manager.request_shutdown)
        def bounded(label, action, limit):
            remaining=max(0,deadline-time.monotonic())
            if not remaining:
                status.note('Skipping '+label.lower()+': shutdown deadline reached; database work remains recoverable.')
                return False
            return status.bounded_step(label,action,min(limit,remaining))
        bounded('Stopping room connections',lambda _:manager.close_rooms(),3)
        bounded('Stopping startup maintenance',lambda _:startup.close(),3)
        if getattr(net,'project_vacuum',None):bounded('Stopping background database vacuum',lambda _:net.project_vacuum.close(),3)
        if getattr(net,'autosave',None):bounded('Stopping project autosave workers',lambda _:net.autosave.close(),3)
        if close_window:bounded('Closing the app window',lambda _:window.close_app(),3)
        bounded('Stopping deep searches and queued repairs',lambda _:net.deep_sweeps.shutdown(),5)
        bounded('Stopping local verifiers',lambda _:net.local_verifiers.close(),5)
        bounded('Stopping lent computers',lambda _:net.lend.close(),5)
        bounded('Stopping the permuter process',lambda _:net.permuter.close(),5)
        if getattr(net,'tool_workers',None):bounded('Stopping the tool workers',lambda _:net.tool_workers.close(),5)
        stopped=bounded('Saving agent recovery and releasing claims',lambda notify:manager.shutdown(notify=notify),30)
        if net.attempt_workers is not None:
            bounded('Stopping compile and judge workers',lambda _:net.attempt_workers.close(),5)
        # Tool-call counts are buffered for FLUSH_SECONDS: a quit soon after the agents' last calls lost them.
        bounded('Saving tool usage counts',lambda _:tool_policy.flush(net),3)
        if stopped:
            bounded('Saving remaining project progress',lambda notify:flush_progress(status,notify),max(0,deadline-time.monotonic()))
        else:
            status.note('Deferring final progress-folder sync until restart because agent recovery cleanup did not finish. '
                        'Already committed matches, drafts and notes remain in the database.')
        bounded('Releasing compiler RAM workspace',lambda _:compiler_ramdisk.close(),5)
        if getattr(net,'project_vacuum',None):
            bounded('Checkpointing open project databases',lambda _:net.project_vacuum.checkpoint_open(),5)

    shutdown_lock=threading.Lock()

    def quit_app() -> None:
        """Quit means quit; keep terminal users informed before each potentially slow step."""
        if not shutdown_lock.acquire(blocking=False):return
        exit_after(QUIT_DEADLINE_SECONDS)  # a quit or SIGTERM that started is final, whatever hangs
        with ShutdownProgress(jobs.logger) as status:
            status.note('Shutting down decompdecomp; preserving saved work.')
            stop_workers(status,close_window=True)
            status.bounded_step('Stopping the Wine compiler runtime',lambda _:wine.stop(),RUNTIME_STOP_SECONDS)
            status.note('Shutdown complete. Exiting.')
        if on_exit is not None:
            on_exit()
        os._exit(0)

    def flush_progress(status, notify=None) -> None:
        """Try every final save and report blocked progress folders in the terminal too."""
        try:
            for slug,error in net.progress.flush(notify=lambda slug:(notify or status.update)(f'Saving project {slug}')).items():
                status.note(f'Could not save project {slug}: {error}')
                jobs.logger.error('could not save %s before exit: %s',slug,error)
        except Exception:  # shutdown must continue even if the progress store itself is damaged
            status.note('Could not flush project progress; see the app log for details.')
            jobs.logger.exception('could not flush progress before exit')
    window.WINDOW = window.Window(home, f"http://127.0.0.1:{port}/", secret, window_ended)
    if gateway is not None and not headless:
        window.WINDOW.through = gateway.window_url  # (its window listener: mcp_gateway.py)
    settings = Settings(home / "settings.json")
    from .compiler_ramdisk import Workspace
    compiler_ramdisk = Workspace()
    compiler_ramdisk.start(settings.data.get("compiler_ramdisk", False), jobs.logger)
    settings.compiler_ramdisk_error = compiler_ramdisk.error
    settings.compiler_ramdisk_path = os.environ.get("DECOMP_COMPILER_TMPDIR", "")
    maintenance.configure_cpu(settings.data.get("maintenance_cpu_percent", 0))
    net.progress.recheck_minutes = settings.data.get("saved_recheck_minutes", progress.RECHECK_MINUTES)
    net.progress.matched_rechecks_paused = settings.data.get("saved_match_rechecks_paused", False)
    if hostenv.in_old_windows_install() and (settings.data.get("auto_update") or settings.data.get("check_updates", True)):
        # updated here from 1.0.2 on Windows: the way back is 1.0.2, which shares these settings and mustn't update
        # itself into this version again (README: Coming from an older version)
        settings.data.update(auto_update=False, check_updates=False)
        settings.save()
    net.cascades.configure(settings.data.get('reuse_auto', True), settings.data.get('reuse_seconds', 120),
                           settings.data.get('reuse_attempts', 128), settings.data.get('iterative_enabled', False),
                           settings.data.get('iterative_seconds', 120), settings.data.get('iterative_attempts', 128),
                           settings.data.get('iterative_threads', 0))
    net.permuter.configure(settings.data)
    workers.configure(net.permuter.parent_threads(settings.data.get("worker_threads")))
    net.permuter.set_background_paused(settings.data.get("background_permuter_paused", False))
    net.auto_compiler = settings.auto_compiler
    net.autopilot_enabled = bool(settings.data.get("autopilot", True))  # also gates the machine drafts' judging
    from .engine import autopilot as autopilot_engine
    autopilot_engine.configure(settings.data)
    from .agent_local_pass import configure as configure_local_repairs
    configure_local_repairs(net,settings.data)
    manager.budget = lambda: float(settings.data.get("budget_usd") or 0)
    from .web_login import WebLogin, remote_origin
    remote_url = remote_origin(settings.data.get('web_remote_url', ''))
    net.web_login = WebLogin(port, remote_url) if headless or settings.data.get('web_interface_enabled', False) else None
    allowed_hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
    if remote_url:
        from urllib.parse import urlsplit
        allowed_hosts.add(urlsplit(remote_url).netloc)

    from . import manual_mcp

    def project_for(agent_id) -> str | None:
        """The one project an agent may work: a helper the app started (mapped while it runs), a connection the user
        created in Agents & models, or an outside agent the user approved there for one project (pairing)."""
        return (manager.project_of(agent_id) or net.pairing_project(agent_id)
                or manual_mcp.project_for(net, settings, agent_id))

    def agent_of(ctx: Context):
        headers = ctx.headers or {}
        auth = headers.get("authorization") or headers.get("Authorization") or ""
        agent = net.authenticate(auth.removeprefix("Bearer ").strip() or None)
        slug = project_for(agent.id)
        if not slug and manual_mcp.is_all(settings, agent.id):
            raise NetworkError("This connection works on any project: call choose_project() to list them, then "
                               "choose_project(project=SLUG) to pick one.")
        if not slug:
            raise NetworkError("This MCP connection is no longer assigned to a project. Create or pair one in "
                               "Agents & models.")
        net.project_activity.touch(slug)
        return agent, slug

    threading.Thread(target=collab.local_addresses, daemon=True).start()  # `tailscale status` can take seconds
    # rooms this computer belongs to reconnect (members keep their place; their agents wait while the host is away)
    begin("Reconnecting rooms")
    net.restore_links()
    begin("Starting background maintenance, autosave and hosted sync")

    from .routes import pairing
    from .sdk_names import name_functions
    def console_start(slug, log):
        log("Checking saved project and console compatibility")
        row = net.project_row(slug)
        if net.project_missing(row):
            log("Its folder is missing: nothing to set up (#265)")
            return
        cfg = json.loads(row['config'])
        if cfg.get('kind') == 'fork' and not cfg.get('platform'):
            row = net.forks.get(slug)[0]
        # #260: after a restart no check is being weighed, so one saved as "checking" waits instead of spinning
        net.rangechecks.normalise(slug)
        net.filecompilers.normalise(slug)
        if net.is_rom(row):
            net.rangechecks.reopen(slug)
        log("Checking optional console upgrades")
        net.console(row).on_start(net, slug, log=log)
        log.check_cancel()
    from ..repair_archive import migrate as migrate_repairs
    startup.add('Move repair evidence',lambda log:migrate_repairs(net,log),with_log=True)
    def restore_lost_profiles(slug, log):
        from . import lost_profiles
        lost_profiles.restore(net, slug, log)
    def repair_stuck_boundaries(slug, log):
        from . import stuck_boundaries
        stuck_boundaries.repair(net, slug, log)

    net.project_activity.maintain(startup, [
        ('Console upgrades', console_start),
        ('SDK naming', lambda slug, log: (log.check_cancel(), name_functions(net, slug))),
        ('Archive verified matches', lambda slug, log: net.match_library.backfill(log, only_changed=True, slug=slug)),
        ('Restore lost compiler profiles', restore_lost_profiles),
        ('Recreate entries a sync joined back', repair_stuck_boundaries),
    ])
    startup.start()
    from . import public_progress as progress_page
    progress_page.start_automatic(net, home, jobs, startup.stop)
    if getattr(net, 'forks', None) is not None and hasattr(net.forks, 'watch_stale_files'):
        # files left not building (a process stopped mid-trial) put back from their last commit: ForkEngine
        threading.Thread(target=net.forks.watch_stale_files, args=(startup.stop,), daemon=True,
                         name='stale-file-watch').start()
    from .database_cleanup import Retention
    net.database_retention = Retention(net,jobs)
    from .project_vacuum import ProjectVacuum
    net.project_vacuum = ProjectVacuum(net, jobs)
    net.project_vacuum.start()
    from . import attempt_workers, render_worker
    net.attempt_workers = attempt_workers.start(home)
    net.progress.renderers = render_worker.start(net, home)  # progress-folder renders off this process's lock
    net.autosave = saves.Autosave(net, settings)
    net.autosave.start()
    from .hosted_sync import Sync
    net.hosted_sync = Sync(net, home)  # verified matches from linked hosted servers (docs/HOSTED.md)
    net.hosted_sync.start()  # follow work and contributions in each ROM project's authoritative progress folder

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
        elif not now.get("model") and options.get("model"):
            now["model"] = options["model"]
        return now
    manager.options_now = options_now
    def resume_work():
        # Project synchronization can rejudge thousands of saved functions. It must not block the HTTP server
        # and window from starting, while the existing project locks still protect the restored work.
        from .. import thread_status
        try:
            # first: a paid spot VM waits on it and powers itself off after 15 idle minutes, so it doesn't queue
            # behind the startup maintenance, which waits for a quiet window and runs one task at a time
            from . import cloud_offload
            with thread_status.step("Going on with interrupted cloud runs"):
                cloud_offload.resume(net, jobs, jobs.logger.info)
        except Exception:
            jobs.logger.exception("Could not go on with interrupted cloud runs")
        try:
            with thread_status.step("Resuming local source recovery"):
                net.source_queue.resume()
        except Exception:
            jobs.logger.exception("Could not resume local source recovery")
        try:
            with thread_status.step("Resuming deep passes"):
                net.deep_sweeps.resume()
        except Exception:
            jobs.logger.exception("Could not resume deep passes")
        try:
            with thread_status.step("Restarting helpers"):
                manager.resume()
        except Exception:
            jobs.logger.exception("Could not resume helpers")

    threading.Thread(target=resume_work, daemon=True, name="resume-work").start()

    begin("Building the agents' tools and the window's pages")
    def choose_project(ctx: Context, project: str) -> str:
        """choose_project for an all-projects manual connection (app/manual_mcp.py)."""
        headers = ctx.headers or {}
        auth = headers.get("authorization") or headers.get("Authorization") or ""
        agent = net.authenticate(auth.removeprefix("Bearer ").strip() or None)
        if not manual_mcp.is_all(settings, agent.id):
            return f"This connection is fixed to {project_for(agent.id)}."
        rows = net.store.all("SELECT slug,name FROM projects ORDER BY name")
        if not project:
            current = project_for(agent.id)
            return ("Projects (call choose_project(project=SLUG)):\n" + "\n".join(f"- {r['slug']}: {r['name']}" for r in rows)
                    + (f"\nCurrently working on {current}." if current else ""))
        slug = manual_mcp.choose(net, settings, agent.id, project)
        net.project_activity.touch(slug)
        return f"Now working on {slug}. Call project_info next; the tool list now matches this project."

    mcp = tools.build_mcp(net, agent_of, observe=manager.record_agent, choose=choose_project,
                          deliver=manager.deliver_user_messages)
    # Read-only tools answered outside this process: by the gateway itself (gateway/src/native.rs) and the reader
    # process (app/tool_reader.py). Both learn which helper works which project, and report what they answered.
    served_elsewhere = [side for side in (gateway, reader) if side is not None]
    if served_elsewhere:
        from . import tool_reader
        tool_reader.watch(net, lambda: [side.changed() for side in served_elsewhere])
        for side in served_elsewhere:
            side.attach(lambda: tool_reader.routes(net, manager, settings, jobs, cached=True),
                        lambda message: tool_reader.apply_report(net, manager, message))
        if gateway is not None:
            gateway.guides = tool_reader.guides
            # Each helper's next claim, prepared for the gateway to hand over at once (app/claim_ahead.py).
            from .claim_ahead import Ahead
            net._claims_ahead = Ahead(net, lambda: dict(manager.assignments))
            net._claims_ahead.start()

    mcp_metadata_limiter = anyio.CapacityLimiter(2)

    async def personalized_instructions(ctx, call_next):
        result = await call_next(ctx)
        if ctx.method not in {'initialize', 'server/discover'}:
            return result
        auth = (getattr(ctx.request, 'headers', None) or {}).get('authorization', '')
        def personalized():
            try:
                agent=net.authenticate(auth.removeprefix('Bearer ').strip() or None)
                slug=project_for(agent.id)
                return manager.instructions_for(agent,slug) if slug else None
            except NetworkError:
                return None
        instructions=await anyio.to_thread.run_sync(personalized,limiter=mcp_metadata_limiter)
        if instructions is not None:
            return ({**result,'instructions':instructions} if isinstance(result,dict)
                    else result.model_copy(update={'instructions':instructions}))
        return result

    mcp._lowlevel_server.middleware.append(personalized_instructions)

    # Each helper sees only the work tools for its project's kind (fewer tool definitions in every request, nothing
    # it shouldn't call).
    from mcp_types import ListToolsResult, PaginatedRequestParams

    async def scoped_tools(ctx, params):
        everything = await mcp.list_tools()
        auth = (getattr(ctx.request, "headers", None) or {}).get("authorization", "")
        checking = (getattr(ctx.request, 'headers', None) or {}).get('x-decomp-connection-check') == '1'
        def select():
            try:
                agent=net.authenticate(auth.removeprefix('Bearer ').strip() or None)
            except NetworkError:
                return ListToolsResult(tools=[])
            slug=project_for(agent.id)
            every=manual_mcp.is_all(settings,agent.id)
            if every:
                keep=set(tools.any_project_tools(net,agent))|{'choose_project'}
            elif not slug:
                return ListToolsResult(tools=[])
            else:
                keep=set(tools.project_tools(net,slug,agent))
            selected=[t for t in everything if t.name in keep]
            # The authenticated wiring probe validates names, not schemas. Saving
            # every full definition here compresses a repeated large payload on
            # the response path and occupies the shared metadata lane. Actual
            # agent discovery still records and receives every complete schema.
            recorded = ([{'name':t.name} for t in selected] if checking else
                        [t.model_dump(mode='json') for t in selected])
            if slug:  # an all-projects connection that hasn't chosen has no project to record it in
                manager.record_agent(agent,slug,'connection_check_tools' if checking else 'tool_definitions',recorded)
            return ListToolsResult(tools=selected)
        return await anyio.to_thread.run_sync(select,limiter=mcp_metadata_limiter)

    mcp._lowlevel_server.add_request_handler("tools/list", PaginatedRequestParams, scoped_tools)

    def guard(request: Request, write: bool = False) -> Response | None:
        if request.headers.get("host") not in allowed_hosts:
            return JSONResponse({"error": "bad host"}, status_code=403)
        if not secrets.compare_digest(window.request_token(request), secret) and not (net.web_login and net.web_login.authorized(request)):
            return JSONResponse({"error": "Sign in at /login to use this server." if net.web_login else "decompdecomp only answers its own window: open it with `decomp`"},
                                status_code=401)
        if net.web_login and request.headers.get('origin') and not net.web_login.same_origin(request):
            return JSONResponse({'error':'Use this server’s own browser page.'}, status_code=403)
        if write and request.headers.get("x-decomp") != "1":
            return JSONResponse({"error": "missing header"}, status_code=403)
        if getattr(jobs, 'source_update_preparing', False) and request.url.path not in (
                '/api/update/runtime', '/api/close', '/api/log'):
            return JSONResponse({'error':'Preparing the source runtime. Wait for restart; no new operations can start.'}, status_code=503)
        if request.url.path in ('/api/project', '/api/function', '/api/function-preview', '/api/map', '/api/compilermap') or (
                request.url.path == '/api/events' and request.query_params.get('recent')):
            startup.touch()
        return None

    async def body(request: Request) -> dict:
        try:
            data = await request.json()
            return data if isinstance(data, dict) else {}
        except ValueError:
            return {}

    ui_limiter = anyio.CapacityLimiter(4)
    fast_limiter = anyio.CapacityLimiter(2)
    # The open project's live feed has its own lane: a slow /api/live (a big overview rebuild) no longer holds the
    # sidebar, quick map and function drawer's lane. /api/stream's checks take one worker for a moment each.
    live_limiter = anyio.CapacityLimiter(2)
    stream_limiter = anyio.CapacityLimiter(1)
    control_limiter = anyio.CapacityLimiter(4)

    # Each lane's requests are recorded while they queue and run: one stuck past 10 s saves the Python stacks of the
    # threads holding its lane (lane_watch.py), which named nothing before when the fast lane jammed for minutes.
    from ..lane_watch import Watch
    from ..ui_diagnostics import current_route
    lanes = Watch(home / "logs" / "request-lane-stacks.log",
                  job_lock_owner=lambda: getattr(jobs._lock, "owner", None))

    def laned(lane, limiter, view=True):
        async def run(fn, *args):
            lanes.start()
            with lanes.queued(lane, current_route.get() or getattr(fn, '__qualname__', '')) as key:
                def work():
                    lanes.running(key)
                    if not view:
                        return fn(*args)
                    with net.progress.view():
                        return fn(*args)
                return await anyio.to_thread.run_sync(work, limiter=limiter)
        return run

    ui_call = laned('ui', ui_limiter)
    # Sidebar and live counters must not wait behind four expensive function/diff requests.
    fast_call = laned('fast', fast_limiter)
    live_call = laned('live', live_limiter)
    stream_call = laned('stream', stream_limiter, view=False)
    control_call = laned('control', control_limiter, view=False)

    async def call(fn, *args):
        # Unbounded like before, but watched: a click (POST /api/autopilot) that took 43 s on a busy home left no stack,
        # because only the bounded lanes were recorded.
        lanes.start()
        with lanes.queued('call', current_route.get() or getattr(fn, '__qualname__', '')) as key:
            def work():
                lanes.running(key)
                return fn(*args)
            return await anyio.to_thread.run_sync(work)

    def fail(e: Exception, code: int = 400) -> JSONResponse:
        if isinstance(e, ReadPending):
            # Another reader is building the shared metadata (read_cache's bounded single-flight wait): a moment's
            # contention, not a bad request. ReadPending is a TimeoutError, so an OSError handler sent it here as a
            # 400 that the Settings page reported as a failure; 503 + Retry-After lets the page try again.
            return JSONResponse({"error": str(e)}, status_code=503, headers={"Retry-After": "1"})
        return JSONResponse({"error": str(e)}, status_code=code)

    def before_restart() -> None:
        if not shutdown_lock.acquire(blocking=False):
            raise NetworkError('decompdecomp is already shutting down. Reopen it before updating.')
        try:
            with ShutdownProgress(jobs.logger) as status:
                status.note('Preparing decompdecomp to restart; preserving saved work.')
                stop_workers(status)
                status.note('Shutdown preparation complete. Ready to restart.')
        finally:shutdown_lock.release()

    # the app's parts add their routes (routes/__init__.py says which is where); forks come after state and projects,
    # whose autopilot and with_project they use
    app = routes.App(net, mcp, home, port, secret, mcp_url, build_id, manager, jobs, settings, allowed_hosts,
                     guard, body, call, fail, ui_call=ui_call, fast_call=fast_call, live_call=live_call, stream_call=stream_call, control_call=control_call, updater=updates.Updater(before_restart, port, secret, restart_failed=on_stay),
                     busy=busy, quit_app=quit_app, web_login=net.web_login, headless=headless, reader=reader, error_reports=reporter)
    from . import web_login
    web_login.register(app)
    for part in (pages, state, projects, repair_feedback, repository_sync, forks, setup, life, rooms, lend, pairing, browser_bridge, data_directories, public_progress):
        part.register(app)

    security = TransportSecuritySettings(enable_dns_rebinding_protection=True, allowed_hosts=sorted(allowed_hosts),
                                         allowed_origins=[f"http://{h}" for h in sorted(allowed_hosts)])
    end()
    return mcp, manager, security, quit_app
