"""The app's own life: updates (updates.py) and the watcher that checks for them, the window, quitting.
"""

from __future__ import annotations

import logging
import os
import subprocess
import threading
import time

from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from ...network import NetworkError
from .. import code_watch, updates, window
from ..app_repair import AppRepair, desktop, recent_repairs
from . import App

page_log = logging.getLogger("decompdecomp.page")
PAGE_ERROR_CHARS, PAGE_STACK_CHARS = 500, 4000  # what one page error may write to the log


FIRST_CHECK_SECONDS = 20  # after the app starts: its own start-up comes first
CHECK_EVERY_SECONDS = 300  # then whether a newer version is out, every five minutes


def register(app: App) -> None:
    mcp, manager, settings = app.mcp, app.manager, app.settings
    guard, body, call, fail, updater = app.guard, app.body, app.call, app.fail, app.updater

    @mcp.custom_route("/api/update", methods=["GET", "POST"])
    async def api_update(request: Request) -> Response:
        """Whether a newer decompdecomp is out (checked now and then; ?refresh=1 now) and, POSTed, installing it."""
        if (bad := guard(request, write=request.method == "POST")):
            return bad
        if request.method == "POST":
            data = await body(request)
            if runtime.job['state'] in ACTIVE:
                return fail(ValueError('Cancel the queued source restart before changing app updates.'))
            if data.get('action') == 'source':
                try:
                    source = await call(updater.set_source, str(data.get('repo') or ''), str(data.get('branch') or 'main'))
                    return JSONResponse({'current': source})
                except ValueError as e:
                    return fail(e)
            try:  # {"channel", "branch"}: get decompdecomp from there from now on (Settings)
                await call(lambda: updater.apply(str(data.get("channel") or ""), str(data.get("branch") or "")))
            except ValueError as e:
                return fail(e)
        refresh = request.query_params.get("refresh") == "1"
        if not refresh and not checking():  # the user turned checks off: only "Check now" asks
            return JSONResponse({"disabled": True, "available": False, "current": await call(updates.installed),
                                 "job": updater.job})
        return JSONResponse(await call(lambda: updater.status(refresh)))

    @mcp.custom_route("/api/update/checkout", methods=["GET", "POST"])
    async def api_checkout(request: Request) -> Response:
        if (bad := guard(request, write=request.method == "POST")):
            return bad
        try:
            if request.method == 'POST':
                data = await body(request)
                return JSONResponse(await call(updater.checkout.start, str(data.get('path') or '')))
            return JSONResponse(await call(updater.checkout.status))
        except ValueError as e:
            return fail(e)

    @mcp.custom_route("/api/error-reports", methods=["GET", "POST"])
    async def api_error_reports(request: Request) -> Response:
        """Whether crash reports are sent (error_reports.py): the user's yes or no, POSTed."""
        if (bad := guard(request, write=request.method == "POST")):
            return bad
        try:
            if request.method == "POST":
                await call(app.error_reports.choose, (await body(request)).get("enabled"))
            return JSONResponse(app.error_reports.status())
        except (ValueError, OSError) as error:
            return fail(error)

    from ..source_runtime import ACTIVE, Runtime
    runtime = Runtime(app)
    app.source_runtime = runtime

    @mcp.custom_route("/api/update/runtime", methods=["GET", "POST"])
    async def api_runtime(request: Request) -> Response:
        if (bad := guard(request, write=request.method == "POST")):
            return bad
        try:
            if request.method == "POST":
                data = await body(request)
                if data.get('action') == 'automatic':
                    return JSONResponse(await call(runtime.configure, data.get('enabled')))
                if data.get('action') == 'cancel':
                    return JSONResponse(await call(runtime.stop))
                return JSONResponse(await call(runtime.start, str(data.get('path') or ''), str(data.get('data_mode') or '')))
            return JSONResponse(await call(runtime.status))
        except (ValueError,OSError) as error:
            return fail(error)

    repair = AppRepair(app.jobs)

    @mcp.custom_route("/api/app-repair", methods=["GET", "POST"])
    async def api_app_repair(request: Request) -> Response:
        if (bad := guard(request, write=request.method == "POST")):
            return bad
        if not desktop(request, app):
            return fail(NetworkError("Open the desktop window to repair app source."), 403)
        try:
            if request.method == "GET":
                if (screen := request.query_params.get("screen")) is not None:
                    return JSONResponse({"repairs": await call(lambda: recent_repairs(app.jobs, screen=screen))})
                return JSONResponse(await call(repair.preview, request.query_params.get("id", "")))
            data = await body(request)
            jid = str(data.get("id") or "")
            if data.get("action") == "start":
                return JSONResponse({"job": await call(repair.start, jid, data.get("log"), data.get("screen"))})
            if data.get("action") == "apply":
                await call(repair.apply, jid)
                return JSONResponse({"applied": True})
            if data.get("action") == "message":
                await call(repair.message, jid, data.get("message"))
                return JSONResponse({"queued": True})
            raise NetworkError("Choose Start repair, Send message or Apply patch.")
        except (NetworkError, ValueError, OSError, subprocess.SubprocessError) as error:
            return fail(error)

    def checking() -> bool:
        return settings.data.get("check_updates", True) is not False and os.environ.get("DECOMP_UPDATES") != "off"

    def watch_updates() -> None:
        """Check now and then; prepare automatic source updates without holding workers; packaged installs wait for idle."""
        time.sleep(FIRST_CHECK_SECONDS)
        while True:
            if not checking():
                time.sleep(CHECK_EVERY_SECONDS)
                continue
            try:
                runtime.check()
                st = updater.status()
                busy = any(s.state in ("starting", "working") for s in manager.sessions.values())
                if st.get("available") and st.get("can_apply") and settings.data.get("auto_update") and not busy and runtime.job["state"] not in ACTIVE:
                    updater.apply()
            except (ValueError, OSError, subprocess.SubprocessError):
                pass
            time.sleep(CHECK_EVERY_SECONDS)

    @mcp.custom_route("/api/window", methods=["POST"])
    async def api_window(request: Request) -> Response:
        """`decomp` run again while the app runs, or the tray icon: open the window, or bring it to the front."""
        if (bad := guard(request, write=True)):
            return bad
        return JSONResponse({"window": await call(window.open_app)})

    @mcp.custom_route("/api/close", methods=["GET", "POST"])
    async def api_close(request: Request) -> Response:
        """The window is being closed. GET: what's still working (the page asks the user then). POST: keep it working
        without the window ({"keep": true}: the tray icon or `decomp` brings it back), or quit."""
        if (bad := guard(request, write=request.method == "POST")):
            return bad
        if request.method == "GET":
            def closing_snapshot():
                running = set(manager.running())
                from ..project_labels import projects as current_projects
                projects = {p['slug']:p['name'] for p in current_projects(app.net)}
                workers = [{'id': s.id, 'name': s.agent_name or s.label, 'project': projects.get(s.slug, s.slug),
                            'slug': s.slug, 'state': s.state, 'why': s.why or ''}
                           for s in list(manager.sessions.values()) if s.id in running]
                with app.jobs._lock:
                    tasks = [{'name': j['kind'], 'phase': (j.get('progress') or {}).get('phase', ''),
                              'function': (j.get('progress') or {}).get('function', '')}
                             for j in app.jobs.jobs.values() if j['state'] == 'running']
                return JSONResponse({"helpers": len(workers), "workers": workers, "tasks": tasks,
                                     "busy": app.busy(), "tray": window.IN_TRAY})
            return await call(closing_snapshot)

        if (await body(request)).get("keep"):
            terminal_note, = await app.imports('decompnet.app.shutdown_progress', ('terminal_note',))
            def keep_working():
                terminal_note("Closing the window; decompdecomp will keep working in the background.",app.jobs.logger,prefix="decompdecomp")
                window.close_app()
            await call(keep_working)
            return JSONResponse({"ok": True})
        threading.Thread(target=app.quit_app, daemon=True).start()
        return JSONResponse({"ok": True})

    @mcp.custom_route("/api/log", methods=["POST"])
    async def api_log(request: Request) -> Response:
        """An error in the page's own scripts, into the app's log: a broken page otherwise leaves nothing behind."""
        if (bad := guard(request, write=True)):
            return bad
        data = await body(request)
        await app.control(lambda: page_log.warning("page: %s (%s)\n%s", str(data.get("message", ""))[:PAGE_ERROR_CHARS],
                         str(data.get("where", ""))[:PAGE_ERROR_CHARS], str(data.get("stack", ""))[:PAGE_STACK_CHARS]))
        app.error_reports.page(str(data.get("message", ""))[:PAGE_ERROR_CHARS], str(data.get("where", ""))[:PAGE_ERROR_CHARS],
                               str(data.get("stack", ""))[:PAGE_STACK_CHARS])
        return JSONResponse({"ok": True})

    @mcp.custom_route("/api/diagnostics", methods=["POST"])
    async def api_diagnostics(request: Request) -> Response:
        """Zip the recent logs for a bug report and show the zip in the file manager: {path, shown}."""
        if (bad := guard(request, write=True)):
            return bad
        from .. import diagnostics

        def make():
            for handler in logging.getLogger().handlers:
                handler.flush()
            path = diagnostics.bundle(app.home)
            return {"path": str(path), "shown": window.wanted() and diagnostics.reveal(path)}
        try:
            return JSONResponse(await call(make))
        except OSError as error:
            return fail(error)

    @mcp.custom_route("/api/quit", methods=["POST"])
    async def api_quit(request: Request) -> Response:
        if (bad := guard(request, write=True)):
            return bad
        threading.Thread(target=app.quit_app, daemon=True).start()
        return JSONResponse({"ok": True})

    code = code_watch.Watch()
    AUTO = "auto_restart_on_code_change"

    @mcp.custom_route("/api/code-change", methods=["GET", "POST"])
    async def api_code_change(request: Request) -> Response:
        """Is the checkout's code on disk newer than what runs (git pull, uv sync)? POST {"action": "restart"}: restart now."""
        if (bad := guard(request, write=request.method == "POST")):
            return bad
        if request.method == "POST":
            if (await body(request)).get("action") != "restart":
                return fail(ValueError("Choose Restart."))
            if not code.enabled:
                return fail(ValueError("Only a source checkout restarts for new code; an installed copy updates from Settings."))
            started = await call(updater.restart_now)
            return JSONResponse({"restarting": started, **await call(code.check)})
        return JSONResponse({**await call(code.check), "auto": bool(settings.data.get(AUTO)),
                             "restarting": updater.job["state"] == "restarting", "error": updater.job.get("error")})

    def watch_code() -> None:
        """Restart into new code by itself, when the user asked: once it has stopped changing and nothing is working."""
        time.sleep(FIRST_CHECK_SECONDS)
        while True:
            time.sleep(code_watch.CHECK_SECONDS)
            try:
                status = code.check()
                if (status["settled"] and settings.data.get(AUTO) and not app.busy()
                        and runtime.job["state"] not in ACTIVE and updater.job["state"] not in ("installing", "restarting", "error")):
                    updater.restart_now()
            except (ValueError, OSError, subprocess.SubprocessError):
                pass

    if code.enabled:
        threading.Thread(target=watch_code, daemon=True, name="code-watch").start()
    threading.Thread(target=watch_updates, daemon=True, name="updates").start()
