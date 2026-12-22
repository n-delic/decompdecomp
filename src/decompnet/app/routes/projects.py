"""Everything under one project: its overview and live feed, the function drawer and diffs, the compiler and its
ranges, the compiler map's survey, export, priorities, notes, suggestions and function-end reports, autopilot.
Each is fn(slug, request, data) wrapped by with_project, which checks the request and answers errors.
"""

from __future__ import annotations

import asyncio
import json
import secrets
import shutil
import sys
import threading
import time
from contextlib import nullcontext
from pathlib import Path

import anyio
from starlette.requests import Request
from starlette.responses import JSONResponse, Response, StreamingResponse

from ... import consoles, hostenv, toolchains
from ...forks.project import SCOPES
from ...network import NetworkError
from ...read_cache import ReadPending, patiently
from .. import compiler_cleanup, saves, window, window_reads
from ..engine import parse_ranges
from ..live_sections import changed, message
from . import App

SHARED_READS = frozenset({'/api/project'})  # GET reads whose identical requests share one answer (shared_read)


def shared_reads():
    """`shared_read(key, start)`: the answer of `start()`, shared by identical requests while one is in flight."""
    reading = {}

    # A page that asks again while its last request still waits for a worker gets that request's answer: 20 copies of
    # one project's /api/project queued at once after a restart, each to be built in turn by the four request workers.

    async def shared_read(key, start):
        if (pending := reading.get(key)) is not None:
            try:
                shared = await asyncio.shield(pending)
            except asyncio.CancelledError:
                if not pending.cancelled():
                    raise  # this request was cancelled itself
                shared = None  # the request it waited for was: ask for itself
            if hasattr(shared, 'body'):
                return Response(content=shared.body, status_code=shared.status_code, headers=dict(shared.headers))
        future = reading[key] = asyncio.get_running_loop().create_future()
        try:
            result = await start()
        except asyncio.CancelledError:
            future.cancel()
            raise
        except BaseException as error:
            future.set_exception(error)
            future.exception()  # (retrieved: no warning when nobody else was waiting)
            raise
        else:
            future.set_result(result)
            return result
        finally:
            if reading.get(key) is future:
                del reading[key]

    return shared_read



STREAM_CHECK_SECONDS = 0.5  # how often /api/stream compares the live feed's change counters
STREAM_PING_SECONDS = 15
STREAM_SECONDS = 300  # a stream's longest life; EventSource reconnects on its own
STREAM_LIMIT = 16  # open streams at once, for every window and browser together


def register(app: App) -> None:
    net, mcp, manager, jobs = app.net, app.mcp, app.manager, app.jobs
    settings, guard, body, call, fail = app.settings, app.guard, app.body, app.call, app.fail

    slow_requests = {}
    render_selftest_last = {}  # the renderer self-test's last result: it needs no project, so one is kept for the app
    compiler_comparisons = {}

    def compiler_comparison(slug):
        with jobs._lock:
            job = jobs.jobs.get(compiler_comparisons.get(slug))
            return ({'id':job['id'], 'state':job['state'], 'scope':job['scope'],
                     'progress':{key:value for key,value in job['progress'].items() if key != 'results'}} if job else None)

    shared_read = shared_reads()

    def with_project(fn):
        async def handler(request: Request) -> Response:
            if (bad := guard(request, write=request.method == "POST")):
                return bad
            data = await body(request) if request.method == "POST" else {}
            slug = data.get("slug") or request.query_params.get("slug", "")
            started = time.monotonic()
            try:
                def perform():
                    if request.url.path == "/api/polishing-checklist":
                        with net.progress.view():
                            return fn(slug, request, data)
                    if request.url.path in ('/api/knowledge/merge', '/api/knowledge/profile'):
                        # Finding metadata is independent of saved code and its compiler.
                        with net.progress.view():
                            return fn(slug, request, data)
                    if request.url.path in ('/api/priority', '/api/variants'):
                        return fn(slug, request, data)  # Metadata is published by autosave, without another recheck here.
                    if request.method == "POST" and request.url.path in (
                        '/api/try', '/api/cross-game/run', '/api/reconcile-matches', '/api/reimport', '/api/code-audit', '/api/missed-functions',
                        '/api/permuter/function', '/api/permuter/offload', '/api/deep-permuter', '/api/play', '/api/play-export', '/api/port-export-options', '/api/port-touch', '/api/port-options', '/api/recompile',
                    ):
                        return fn(slug, request, data)  # The worker synchronizes; return its job without waiting.
                    if request.method == "GET" or request.url.path == "/api/permuter/pass":
                        # Deep-pass controls schedule local workers; the workers synchronize before judging.
                        # Starting/stopping or reading their status must not wait for a project sync.
                        # A restored project's byte checks can take minutes. Show the saved database
                        # while they run; mutations and the judge retain their synchronization gate.
                        with net.progress.view():
                            return fn(slug, request, data)
                    # These operations need no second import while a saved-code recheck is active.
                    foreground = request.url.path in ("/api/note", "/api/release")
                    with net.progress.foreground() if foreground else nullcontext():
                        result = fn(slug, request, data)
                        if foreground:
                            net.progress.foreground_changed(slug, str(data.get("function") or data.get("name") or ""))
                            net.progress.sync(slug, force=True)
                            return result
                    # Starting or stopping Autopilot changes no saved file, and its judging runs with synchronize=False:
                    # the forced sync after it held the click for 43 s on a busy home. The autosave keeps files current.
                    # A scheduled comparison must return its job ID before any saved-file
                    # synchronization, so the UI can follow progress and offer Stop immediately.
                    comparison_started = request.url.path == "/api/compilermap" and data.get("all_installed")
                    # The per-function publisher uses current DB inputs with exact/revision
                    # guards. Let autosave export it rather than blocking the response on a full import.
                    function_profile = request.url.path == '/api/compiler' and data.get('function')
                    if request.method == "POST" and not function_profile and request.url.path not in ("/api/autopilot", "/api/verification", "/api/compiler/test-default", "/api/compiler/compare", "/api/agent-review", "/api/data-regions", "/api/rom-explorer", "/api/rom-explorer/annotation", "/api/rom-explorer/preview", "/api/rom-explorer/loaders", "/api/rom-explorer/inspect", "/api/rom-explorer/discovery", "/api/knowledge/verify") and not comparison_started and not (request.url.path == "/api/suggestion" and data.get("background") and data.get("action") in ("apply", "apply-all")) and (project := net.store.one("SELECT * FROM projects WHERE slug=?", slug)) \
                            and not net.project_missing(project):
                        net.progress.sync(slug, force=True)
                    return result
                reader = app.fast_call if (request.url.path == '/api/compilermap' and request.query_params.get('view') == 'comparison') or (request.url.path == '/api/project' and request.query_params.get('quick') == '1') or (request.url.path == '/api/function' and request.query_params.get('quick') == '1') else app.ui_call
                if request.url.path == '/api/live':
                    reader = app.live_call or app.fast_call
                response, = await app.imports('decompnet.request_timing', ('response',))
                def respond():
                    from ..project_activity import current_project
                    token = current_project.set(slug)
                    try:
                        policy = getattr(net, 'project_activity', None)
                        if policy is not None:policy.touch(slug)
                        return response(perform, started, JSONResponse, request.url.path)
                    finally:current_project.reset(token)
                execute=(reader or call) if request.method=="GET" else call
                if request.url.path in ('/api/cross-game/run', '/api/port-export-options', '/api/port-touch', '/api/port-options', '/api/port-inspector') or (
                    request.url.path == '/api/recompile' and 'preview' not in request.query_params
                ) or (request.url.path == '/api/play-export' and not data.get('show')):
                    execute=app.control
                if request.url.path=='/api/rom-explorer/discovery' and (request.query_params.get('view')=='activity' or data.get('action')=='stop'):
                    execute=app.control  # Discovery admission/cancellation must not queue behind builds.
                if request.method == 'GET' and request.url.path in SHARED_READS:
                    return await shared_read((request.url.path, tuple(sorted(request.query_params.multi_items()))),
                                             lambda: execute(respond))
                return await execute(respond)
            except (NetworkError, ValueError, toolchains.ToolchainError, OSError) as e:
                return fail(e)
            finally:
                elapsed = time.monotonic() - started
                path = request.url.path
                if request.method == 'GET' and elapsed >= 0.5 and started - slow_requests.get(path, float('-inf')) >= 60:
                    slow_requests[path] = started
                    await app.control(lambda: jobs.logger.warning('Slow UI request %s %.3fs (includes worker queue and response encoding)', path, elapsed))
        return handler

    def g_boundary_evidence(slug, request, data):
        from .. import boundary_evidence, boundary_investigations
        packet=boundary_evidence.read(net,slug,request.query_params.get('function',''))
        return {**packet,'suggestions':boundary_investigations.suggestions(net,slug,packet)}

    def g_boundary_investigations(slug, request, data):
        name=request.query_params.get('function','')
        net._function(name,slug)
        return {'sessions':[{'id':s.id,'state':s.state,'why':s.why,'error':s.error,'label':s.label}
                            for s in manager.sessions.values() if s.slug==slug and s.options.get('task')=='boundary'
                            and s.options.get('boundary_function')==name]}

    def p_boundary_repairs(slug, request, data):
        from .. import boundary_repairs as repairs
        if request.method == 'GET':return {**repairs.audit(net,slug),'safe_job':jobs.active((repairs.safe_job_kind(slug),))}
        action=data.get('action')
        if action=='apply_safe':
            # One run per project: a second click follows the running one instead of starting another.
            with jobs._lock:
                running=jobs.active((repairs.safe_job_kind(slug),))
                return {'job':running['id'] if running else jobs.start(repairs.safe_job_kind(slug),lambda log:repairs.apply_safe(net,slug,log),project=slug,
                                                                         cancel_message='Safe boundary fixes stopped. Fixes already applied are kept and can be undone.')}
        if action=='automatic':return repairs.set_entry_fixes(net,slug,data.get('enabled'))
        if action=='preview':return repairs.public(repairs.preview(net,slug,data.get('function'),data.get('repair'),data.get('end'),entry=data.get('entry')))
        if action=='undo':return {'job':jobs.start('Undo boundary decision',lambda log:repairs.undo(net,slug,data.get('key'),log))}
        return {'job':jobs.start('Verify boundary repair',lambda log:repairs.apply(net,slug,data.get('function'),data.get('repair'),data.get('revision'),data.get('image'),data.get('end'),data.get('note',''),log,entry=data.get('entry')))}

    def p_agent_proposals(slug, request, data):
        """What agents proposed for the user to approve (agent_proposals): list, approve, dismiss, undo."""
        from .. import agent_proposals as proposals
        if request.method == 'GET':
            listed = proposals.listing(net, slug)
            for item in listed['items']:
                running = jobs.active((proposals.job_kind(slug, item['id']),))
                item['job'] = running['id'] if running else None
            return listed
        action, pid = data.get('action'), str(data.get('id', ''))
        if action == 'dismiss':
            return proposals.dismiss(net, slug, pid)
        if action not in ('approve', 'undo'):
            raise NetworkError('Choose approve, dismiss or undo.')
        # One run per proposal: a second click (or another window) follows the running one.
        kind = proposals.job_kind(slug, pid)
        with jobs._lock:
            running = jobs.active((kind,))
            if running:
                return {'job': running['id']}
            work = proposals.approve if action == 'approve' else proposals.undo
            return {'job': jobs.start(kind, lambda log: work(net, slug, pid, log), project=slug,
                                     cancel_message='Stopped before anything was saved; the proposal is still pending.' if action == 'approve' else 'Undo stopped before anything changed.')}

    def p_symbol_names(slug, request, data):
        from .. import symbol_names
        rows = data.get('names')
        pairs = symbol_names.prepare(net, slug, rows)
        message = str(data.get('message') or 'Restore verified symbol names')[:4000]
        if data.get('preview', False):
            return {'renames': len(pairs)}
        return {'job': jobs.start('Restore symbol names',
                                 lambda log: symbol_names.apply(net, slug, rows, message, log))}

    def p_data_regions(slug, request, data):
        from .. import data_regions
        if request.method == 'POST':
            return data_regions.decide(net,slug,data.get('id',''),data.get('action',''))
        return data_regions.listing(net,slug)

    def g_agent_reviews(slug, request, data):
        from ..agent_review import listing
        return listing(net,slug)

    def p_agent_review(slug, request, data):
        from ..agent_review import dismiss
        before = data.get('before')
        if not isinstance(before, (int, float)):
            raise NetworkError('Refresh the review, then dismiss again.')
        return dismiss(net,slug,before,None if data.get('all') is True else str(data.get('function','')))

    def p_overview(slug, request, data):
        settings.data["last_project"] = slug
        settings.save()
        overview = net.overview(slug, quick=True) if request.query_params.get("quick") == "1" else net.overview(slug)
        if not overview.get("missing"):
            net.warm_briefs_soon(slug)  # the project is open: agents' first briefs come next
        return overview

    def p_live(slug, request, data):
        from ..live_sections import compact, parse_sections
        q = request.query_params
        # `only`: the sections /api/stream said moved (feed, claims, overview, sessions); the rest isn't read
        sections = parse_sections(q.get('only'))
        out = net.live(slug, int(q.get("e", 0) or 0), int(q.get("a", 0) or 0), sections=sections)
        if sections is None or 'sessions' in sections:
            try:
                since = json.loads(q.get("s") or "{}")
            except ValueError:
                since = {}
            out["sessions"] = manager.snapshot(since if isinstance(since, dict) else {}, project=slug)
        if q.get('compact') == '1':
            out = compact(out, q.get('v'))
        else:
            out.pop('versions', None)
        return out

    def p_transcript(slug, request, data):
        q = request.query_params
        if request.method == 'POST':
            return manager.transcripts.export(slug, int(data.get('helper', 0)))
        return manager.transcript(slug, int(q.get('helper', 0)), int(q.get('session', 0)),
                                  int(q.get('after', 0)), int(q.get('before', 0)), whole=q.get('whole') == '1')

    def p_transcript_message(slug, request, data):
        return manager.send_user_message(slug, data.get('helper', 0), data.get('text', ''))

    def g_transcript_image(slug, request, data):
        """Serve a playthrough screenshot PNG inside `<project>/build/screenshots/` as a data URL."""
        import base64

        rel = (request.query_params.get('file') or '').strip()
        if not rel or not rel.lower().endswith('.png'):
            raise NetworkError('Invalid screenshot file.')
        with net.progress.view():
            root = Path(net.project_row(slug)['root'])
        base = (root / 'build' / 'screenshots').resolve()
        target = (base / rel).resolve()
        if not target.is_relative_to(base) or not target.is_file():
            raise NetworkError('Screenshot image not found.')
        if target.stat().st_size > 4 * 1024 * 1024:
            raise NetworkError('Screenshot image is too large to preview.')
        return {'url': 'data:image/png;base64,' + base64.b64encode(target.read_bytes()).decode('ascii'), 'file': rel}

    def p_compiler_default_test(slug, request, data):
        from .. import compiler_default_test
        if data.get('action')=='nonmatches':
            # Reopening the same profile drawer follows the existing project task.
            key=(slug,json.dumps(data.get('profile'),sort_keys=True))
            with jobs._lock:
                active=getattr(net,'_nonmatch_test_jobs',None)
                if active is None:active=net._nonmatch_test_jobs={}
                for scope,identity in list(active.items()):
                    if jobs.jobs.get(identity,{}).get('state')!='running':active.pop(scope)
                previous=active.get(key)
                if previous and jobs.jobs.get(previous,{}).get('state')=='running':return {'job':previous}
                active[key]=jobs.start('Test compiler profile as default',
                    lambda log:compiler_default_test.run(net,slug,data.get('profile'),log,nonmatches=True))
                return {'job':active[key]}
        return {"job": jobs.start("Test compiler profile as default", lambda log:(compiler_default_test.check_affected(net, slug, data.get('profile'), data.get('functions'), log) if data.get('action') == 'check-affected' else compiler_default_test.apply_matches(net, slug, data.get('profile'), data.get('functions'), log, safe_ranges=data.get('action') == 'apply-safe-range', receipt=data.get('receipt')) if data.get('action') in ('apply-matches', 'apply-safe-range') else compiler_default_test.replace_default(net, slug, data.get('profile'), log) if data.get('action') == 'replace' else compiler_default_test.run(net, slug, data.get('profile'), log, nonmatches=data.get('action') == 'nonmatches', save_passes=data.get('action') == 'nonmatches')))}

    def p_compiler_cleanup(slug, request, data):
        net._rom_only(slug, "compiler profile cleanup")
        return {"job": jobs.start("compiler-cleanup", lambda log: compiler_cleanup.cleanup(
            net, slug, log,
            source_profile=data.get("profile"),
            shrink=bool(data.get("shrink")),
            repair=bool(data.get("repair")),
        ))}

    def p_compiler_outliers(slug, request, data):
        net._rom_only(slug, "outlier compiler profiles")
        if request.method == "GET":
            return compiler_cleanup.outliers(net, slug)
        return {"job": jobs.start("compiler-rematch-outliers", lambda log: compiler_cleanup.rematch_outliers(
            net, slug,
            source_profile=data.get("profile"),
            functions=data.get("functions"),
            log=log,
        ), project=slug)}

    def p_compiler_compare(slug, request, data):
        """Try one profile's matches with another (read-only), or move the ones that stay byte-identical."""
        net._rom_only(slug, "comparing compiler profiles")
        source, target, action = data.get("profile"), data.get("target"), data.get("action", "compare")
        if action == "compare":
            work = lambda log: compiler_cleanup.compare(net, slug, source, target, log)
        elif action == "move":
            work = lambda log: compiler_cleanup.cleanup(net, slug, log, source_profile=source, target_profile=target)
        else:
            raise NetworkError("Choose compare or move.")
        return {"job": jobs.start("compiler-compare", work, project=slug,
                                  cancel_message="Comparison stopped. No settings changed.")}

    def p_unverified_profiles(slug, request, data):
        """Function-only compiler settings no match supports (GET: how many, any running recheck; POST: recheck
        them, or undo the last one: app/unverified_profiles.py)."""
        from .. import unverified_profiles
        kinds = ("function-settings-recheck", "function-settings-undo")
        if request.method == "GET":
            with net.progress.view():
                return {**unverified_profiles.summary(net, slug), "job": jobs.active(kinds, project=slug)}
        net._rom_only(slug, "rechecking function compiler settings")
        if (active := jobs.active(kinds, project=slug)) is not None:
            return {"job": active["id"], "already_running": True}
        action = data.get("action")
        if action == "recheck":
            return {"job": jobs.start(kinds[0], lambda log: unverified_profiles.recheck(net, slug, log), project=slug,
                                      cancel_message="Recheck stopped. Settings already rechecked stay as they are now.")}
        if action == "undo":
            return {"job": jobs.start(kinds[1], lambda log: unverified_profiles.undo(net, slug, log), project=slug,
                                      cancel_message="Restoring stopped before any setting changed.")}
        raise NetworkError("Choose recheck or undo.")

    def p_compiler(slug, request, data):
        if data.get("function"):
            # A user's Apply waits out the app's own saves and rechecks and runs again (as agents' tool calls do,
            # tools._undisturbed): a match found by a comparison was refused with "Progress changed while this
            # attempt compiled" whenever a background save landed during its compile.
            from ..progress import ProgressMoved
            deadline = time.monotonic() + 90
            while True:
                try:
                    return net.apply_function_compiler(slug, str(data["function"]), str(data.get("toolchain", "")),
                                                       data.get("flags") or [], allow_non_improving=data.get("allow_non_improving") is True)
                except ProgressMoved:
                    if time.monotonic() >= deadline:
                        raise
                    while slug in net.progress.rechecking and time.monotonic() < deadline:
                        time.sleep(0.1)
                    time.sleep(0.05)
        if net.fork_slug(slug) and "auto" not in data and "released" not in data:  # its source files each have a compiler (DS)
            tc = str(data.get("toolchain", ""))
            if not str(data.get("ranges") or "").strip():  # the whole game: every file, one at a time
                return {"job": jobs.start("compiler", lambda log: net.forks.set_compiler_everywhere(slug, tc, log))}
            said = net.forks.set_compiler_ranges(slug, parse_ranges(str(data["ranges"])), None if data.get("remove") else tc)
            return net.overview(slug) | {"said": said, "reopened": []}
        reopened = []
        if "released" in data:  # the game's year: compilers newer than it are never used
            net.set_released(slug, data["released"])
        elif "auto" in data:  # this project's suggestions apply by themselves once proven, or wait for the user
            net.set_auto_adjust(slug, bool(data["auto"]))
        elif str(data.get("ranges") or "").strip():  # these address ranges only (or back to the project's: remove)
            reopened = net.set_compiler_ranges(slug, parse_ranges(str(data["ranges"])),
                                               None if data.get("remove") else str(data.get("toolchain", "")),
                                               data.get("flags") or None, reopen=bool(data.get("reopen")))
        else:
            def change_compiler(log):
                net.set_compiler(slug, str(data.get("toolchain", "")), data.get("flags") or None, log=log)
                return {"said": "Compiler settings saved; all affected matches checked."}
            return {"job": jobs.start("compiler", change_compiler)}
        return net.overview(slug) | {"reopened": reopened}

    def p_export(slug, request, data):
        def work(log):
            res = net.export_rom(slug, log=log)
            return {k: v for k, v in res.items() if k != "log"} | {"log": res.get("log", "")[-1500:]}
        return {"job": jobs.start("export", work)}

    def p_project_layout(slug, request, data):
        """Lay a ROM project out as a project folder (engine.setup_project_layout), in the background."""
        return {"job": jobs.start("project-layout", lambda log: net.setup_project_layout(slug, log=log), project=slug)}

    def p_data_unit(slug, request, data):
        from .. import data_units
        if request.method == "GET":
            return data_units.unit(net, slug, request.query_params.get("name", ""))
        result = data_units.compile_data(net, slug, str(data.get("name", "")), str(data.get("source", "")))
        return {"exact": result.exact, "problems": result.problems, "size": result.size, "span": result.span}

    def p_data_drafts(slug, request, data):
        """Draft the game's data as typed C from its code (app/data_drafts.py), in the background."""
        from .. import data_drafts

        def work(log):
            counts = data_drafts.run(net, slug, log)
            return {k: v for k, v in counts.items() if k != "reasons"} | {"reasons": dict(sorted(
                counts["reasons"].items(), key=lambda kv: -kv[1])[:6])}
        return {"job": jobs.start("data-drafts", work, project=slug)}

    def p_pc_compile(slug, request, data):
        """Compile the game's C for a PC and keep what breaks (port/pc_compile.py), in the background."""
        from ...port import pc_compile
        return {"job": jobs.start("pc-compile", lambda log: pc_compile.check(net, slug, log), project=slug)}

    def p_port_identity(slug, request, data):
        """The user confirms which library function a function is, for the port (port/identities.py)."""
        from ...port import identities
        agent, _ = net.local_agent("you")
        return {"message": identities.confirm(net, agent, slug, str(data.get("function", "")),
                                              str(data.get("name", "")), str(data.get("note", "")))}

    def p_rename_calls(slug, request, data):
        """Rewrite calls by a function's old name to its name now, each function judged twice
        (port/renamed_calls.py), in the background."""
        from ...port import renamed_calls
        return {"job": jobs.start("rename-calls", lambda log: renamed_calls.fix(net, slug, log), project=slug)}

    def p_dev_boot(slug, request, data):
        """The game's dev boot (port/dev_boot.py): GET what is recorded; POST {"action": "test"} runs the port with
        it again in the background and keeps the verdict, {"action": "forget"} drops it."""
        from ...port import dev_boot
        if request.method == "GET":
            return {**dev_boot.read(net, slug), "available": net.console(net.project_row(slug, sync=False)).port_kit is not None,
                    "job": jobs.active(("dev-boot",), project=slug)}
        action = data.get("action")
        if action == "forget":
            dev_boot.forget(net, slug)
            return dev_boot.read(net, slug)
        if action != "test":
            raise NetworkError("Say what to do with the dev boot: test or forget.")
        return {"job": jobs.start("dev-boot", lambda log: dev_boot.retest(net, slug, log), project=slug)}

    def p_fix_calls(slug, request, data):
        """Rewrite each function its callers disagree with (the last WebAssembly build's calls.json) the way they
        call it, each judged by the game's own compiler (port/call_fixes.py), in the background."""
        from ...port import call_fixes
        return {"job": jobs.start("fix-calls", lambda log: call_fixes.fix(net, slug, log), project=slug)}

    def require_port_build(data):
        if data.get("build_mode", "compatibility") != "compatibility" or data.get("runtime", "wasm") != "wasm":
            raise NetworkError("Choose N64 compatibility and the decompdecomp runtime to play or export today.")

    def p_play(slug, request, data):
        """Build the game for the PC and run it with its live view in the browser (port/wasm/play.py), in the
        background; Stop ends it."""
        from ...port.wasm import play
        if data.get("stop"):
            stopped, recording = play.stop_with_recording(slug)
            return {"stopped": stopped, **({"recording": recording} if recording is not None else {})}
        runtime = data.get("runtime", "wasm")
        if data.get("build_mode", "compatibility") != "compatibility":
            require_port_build(data)
        adapter = play.native_adapter(net, slug, runtime) if runtime != "wasm" else None
        compare = bool(data.get("compare"))  # beside the console: port/wasm/side_by_side.py
        rec_req = data.get("record_playthrough")
        rep_req = data.get("replay_playthrough")
        if (view := play.running_result(slug)):
            if (bool(adapter) == view.get("native", False) and compare == view.get("compare", False)
                    and bool(rec_req) == bool(view.get("recording")) and bool(rep_req) == bool(view.get("replaying"))):
                return view
            raise NetworkError("Stop the running game before switching runtimes, playing beside the console, or recording/replaying a playthrough.")
        if (building := jobs.active(("play",), project=slug)):  # a second click, or another window: the same build
            return {"job": building["id"]}
        boot = bool(data.get("dev_boot"))  # start in the recorded dev boot's state (port/dev_boot.py)
        record_cfg = None
        replay_cfg = None
        if isinstance(rep_req, dict):
            from ...port import playthrough
            pid = str(rep_req.get("id") or playthrough.DEFAULT_ID)
            existing = playthrough.read(net, slug, pid)
            if not str(existing.get("inputs") or "").strip():
                raise NetworkError("This playthrough has no saved controller script to replay.")
            boot = boot or bool(existing.get("dev_boot"))
            replay_cfg = {
                "playthrough_id": existing["id"],
                "name": existing["name"],
                "inputs": existing["inputs"],
                "clock": existing.get("clock") or "vi",
                "vtime": bool(existing.get("vtime", False)),
            }
        if isinstance(rec_req, dict):
            from ...port import playthrough
            mode = str(rec_req.get("mode") or "extend").strip().lower()
            raw_start = rec_req.get("start_vi")
            start_explicit = raw_start not in (None, "")
            try:
                start_vi = int(raw_start) if start_explicit else 0
            except (TypeError, ValueError) as exc:
                raise NetworkError("Start VI must be an integer.") from exc
            if start_vi < 0 or start_vi > playthrough.MAX_VI:
                raise NetworkError(f"Start VI must be between 0 and {playthrough.MAX_VI}.")
            if mode == "create":
                existing_list = playthrough.list_playthroughs(net, slug)
                req_name = str(rec_req.get("name") or "").strip() or (
                    playthrough.DEFAULT_NAME if not existing_list else "Recorded playthrough"
                )
                use_boot = boot or bool(rec_req.get("dev_boot"))
                created = playthrough.create(net, slug, req_name, dev_boot=use_boot)
                boot = use_boot
                record_cfg = {
                    "playthrough_id": created["id"],
                    "name": created["name"],
                    "extend": False,
                    "existing_inputs": "",
                    "start_vi": start_vi,
                    "start_vi_explicit": start_explicit,
                }
            elif mode == "extend":
                pid = str(rec_req.get("id") or playthrough.DEFAULT_ID)
                existing = playthrough.read(net, slug, pid)
                boot = boot or bool(existing.get("dev_boot"))
                record_cfg = {
                    "playthrough_id": existing["id"],
                    "name": existing["name"],
                    "extend": True,
                    "existing_inputs": existing.get("inputs") or "",
                    "start_vi": start_vi,
                    "start_vi_explicit": start_explicit,
                }
            else:
                raise NetworkError("record_playthrough.mode must be 'extend' or 'create'.")

        def launch(log):
            if adapter:
                return play.play(net, slug, log, adapter=adapter, dev_boot=boot)
            if compare:
                return play.play(net, slug, log, compare=True, dev_boot=boot)
            return play.play(net, slug, log, dev_boot=boot, record_playthrough=record_cfg, replay_playthrough=replay_cfg)

        return {"job": jobs.start("play", launch, project=slug)}

    def port_export_options(slug, request, data):
        """Save export targets in the project database and discover an active export before port readiness scans."""
        from ...port.wasm.export import target_selection

        project = net.project_row(slug, sync=False)
        store = net.project_store(project["id"])
        key = f"port-export-options:{project['id']}"
        if request.method == "POST":
            selected = target_selection(data.get("targets"))
            with store.tx() as db:
                db.execute("INSERT OR REPLACE INTO settings VALUES(?,?)", (key, json.dumps(selected)))
            return {"targets": selected}

        row = store.one("SELECT value FROM settings WHERE key=?", key)
        return {"targets": json.loads(row["value"]) if row else [], "available": net.is_rom(project),
                "mac": sys.platform == "darwin", "job": jobs.active(("play-export",), project=slug)}

    def port_touch(slug, request, data):
        """The touchscreen exports' on-screen touch controls (port/wasm/touch.py): read, saved, or back to default."""
        from ...port.wasm import touch

        if request.method == "POST":
            if data.get("reset"):
                return {"layout": touch.save(net, slug, touch.default_layout()), "buttons": touch.BUTTONS}
            return {"layout": touch.save(net, slug, data.get("layout")), "buttons": touch.BUTTONS}
        return {"layout": touch.read(net, slug), "buttons": touch.BUTTONS, "shapes": touch.SHAPES}

    def port_options(slug, request, data):
        """The optional features of the project's port (port/wasm/options.py): read with the card's rows, or saved."""
        from ...port.wasm import options

        if request.method == "POST":
            return {"options": options.save(net, slug, data.get("options")), "rows": options.card()}
        return {"options": options.read(net, slug), "rows": options.card()}

    def port_inspector(slug, request, data):
        """The browser port's inspector watch list (port/wasm/inspector.py): read, or saved (a symbol's name or an address, a type)."""
        from ...port.wasm import inspector

        if request.method == "POST":
            return {"config": inspector.save(net, slug, data.get("config") or inspector.default_config()), "types": list(inspector.TYPES)}
        found = request.query_params.get("symbols")  # the editor's search box: project symbols containing the text
        if found is not None:
            needle = found.strip().lower()
            names = inspector.project_symbols(net, slug)
            hits = sorted((n, a) for n, a in names.items() if needle in n.lower())[:30]
            return {"symbols": [[n, a] for n, a in hits]}
        return {"config": inspector.read(net, slug), "types": list(inspector.TYPES)}

    def port_inspector_layout(slug, request, data):
        """The inspector editor's struct picker: the fields guess_struct's layout gives a global or a function's pointer
        argument (nothing is saved; it reads the whole game's code, so it is not on the control queue)."""
        return {"layout": net.struct_fields(slug, str(data.get("argument") or ""), data.get("function") or None)}

    def p_play_export(slug, request, data):
        """Build the selected targets in one cancellable job, or open an existing export's folder."""
        from ...port.wasm import export, play

        kind = str(data.get("kind") or "")
        if data.get("show"):
            if kind not in export.KINDS:
                raise ValueError("Choose an exported target to open.")
            repo, _, _ = play.game(net, slug)
            folder = repo / "port" / "wasm" / "export" / kind
            if not folder.is_dir():
                raise ValueError("Nothing is exported there yet: export it first.")
            if app.web_login and not secrets.compare_digest(window.request_token(request), app.secret):
                return {"ok": False, "message": f"The export is on the server, in {folder}"}
            why = hostenv.open_folder(folder)
            return {"ok": why is None, "message": why}

        require_port_build(data)
        if "targets" in data:
            targets = export.target_selection(data["targets"])
            if not any(target in export.KINDS for target in targets):
                raise ValueError("Select at least one export target.")
            def run(log):
                return export.export_selected(net, slug, targets, log, release=bool(data.get("release")))
        else:
            if kind not in export.KINDS:
                raise ValueError("Choose what to export.")
            def run(log):
                return export.export(net, slug, kind, log, simd=bool(data.get("simd")) and kind == "web",
                                     release=bool(data.get("release")))

        with jobs._lock:
            if running := jobs.active(("play-export",), project=slug):
                return {"job": running["id"]}
            return {"job": jobs.start("play-export", run, project=slug, cancel_message="Export stopped.")}

    def p_asset_map(slug, request, data):
        """Write the ROM's data as the kit's extractor config into the project's folder (port/asset_map.py)."""
        from ...port import asset_map
        with net.progress.view():
            return asset_map.write(net, slug)

    def p_asset_extract(slug, request, data):
        """Extract the asset map from the user's ROM with the kit's extractor, and check it (in the background: the
        first run builds Torch)."""
        from ...port import asset_map
        return {"job": jobs.start("asset-extract", lambda log: asset_map.extract(net, slug, log), project=slug)}

    def port_recompile(slug, request, data):
        """Check the ROM split using the console's static recompiler, with a job the panel can reattach to."""
        from .. import recompile, recompile_review

        project = net.project_row(slug, sync=False)
        rom = net.is_rom(project)
        available = rom and net.console(project).recompiler is not None
        if request.method == "GET" and "preview" in request.query_params:
            if not available:
                raise NetworkError("Assembly review needs a supported ROM project.")
            try:
                revision = float(request.query_params.get("revision", ""))
                address = int(request.query_params["preview"])
            except ValueError:
                raise NetworkError("Choose a function from the latest N64Recomp report.") from None
            return recompile_review.preview(net, project, revision, address)
        with jobs._lock:
            running = jobs.active(("recompile", "recompile-review"), project=slug)
            if request.method == "GET":
                return {"recomp_available": available, "mode": "rom" if rom else "project", "job": running}
            if not available:
                raise NetworkError("Recompilation needs an imported ROM and a static recompiler for its console.")
            if running:
                return {"job": running["id"]}
            if "addresses" in data:
                def apply(log):
                    return recompile_review.add(net, slug, data.get("revision"), data["addresses"], log)
                return {"job": jobs.start("recompile-review", apply, project=slug,
                                          cancel_message="Adding functions stopped. Refresh to check the split.")}
            return {"job": jobs.start("recompile", lambda log: recompile.run(net, slug, log), project=slug,
                                      cancel_message="Recompilation stopped.")}

    def p_behaviour_check(slug, request, data):
        """Check behaviour: every matched function's first call through its recompiled and decompiled C
        (app/behaviour.py), in the background; Stop keeps what was checked."""
        from .. import behaviour
        try:
            vis = int(data.get("vis") or 3600)
        except (TypeError, ValueError):
            raise NetworkError("How far to run is a number of VIs (60 a second)") from None
        if not 60 <= vis <= 60 * 60 * 5:
            raise NetworkError("Run the game for 60 to 18,000 VIs (one second to five minutes)")
        text = str(data.get("input") or "")[:20000]
        return {"job": jobs.start("behaviour-check", lambda log: behaviour.batch(net, slug, vis, text, log=log),
                                  project=slug)}

    def p_render_scan(slug, request, data):
        """Scan for rendering faults: run the port headless with a scripted controller and look through the frames it
        shows (port/render_scan.py), in the background; Stop ends the run."""
        from pathlib import Path

        from ...port import render_scan
        if request.method == "GET":  # the last scan's findings, with the flagged frames' pictures, for the drawer
            return render_scan.summary(Path(net.project_row(slug, sync=False)["root"])) or {"findings": []}
        try:
            seconds, every = int(data.get("seconds") or 60), int(data.get("every") or 6)
        except (TypeError, ValueError):
            raise NetworkError("How long to run is a number of seconds, and how often to look a number of frames") from None
        if not 5 <= seconds <= 600:
            raise NetworkError("Run the game for 5 to 600 seconds")
        if not 1 <= every <= 60:
            raise NetworkError("Look at every 1st to 60th frame")
        text = str(data.get("input") or "")[:20000]
        with jobs._lock:
            if (running := jobs.active(("render-scan",), project=slug)):  # a second click follows the run
                return {"job": running["id"]}
            return {"job": jobs.start("render-scan", lambda log: render_scan.scan(
                net, slug, seconds=seconds, every=every, input=text, log=log), project=slug)}

    def p_render_selftest(slug, request, data):
        """The renderer's self-test (consoles/n64/render_selftest.py): GET says whether this project's console has one,
        its last result and a running job; POST runs it in the background (a homemade picture, no game data)."""
        with net.progress.view():
            kit = net.console(net.project_row(slug, sync=False)).port_kit
        test = getattr(kit, "renderer_selftest", None)
        if test is None:
            return {"available": False}
        if request.method == "GET":
            return {"available": True, "last": render_selftest_last.get("result"),
                    "job": jobs.active(("render-selftest",), project=slug)}

        def run(log):
            log("Building the renderer and drawing the test picture")
            result = test()
            if result is None:
                raise NetworkError("The self-test builds the renderer with a C compiler (cc, clang or gcc), and none was found.")
            render_selftest_last["result"] = result
            bad = sum(not cell["ok"] for cell in result["cells"])
            log("Every cell is right." if not bad else f"{bad} of {len(result['cells'])} cells are wrong.")
            return result

        with jobs._lock:
            if (running := jobs.active(("render-selftest",), project=slug)):  # a second click follows the run
                return {"job": running["id"]}
            return {"job": jobs.start("render-selftest", run, project=slug)}

    def p_function_trace(slug, request, data):
        """The function trace (app/function_trace.py): GET the saved one (each scene's counts, and each traced
        function's scenes) with the running job; POST runs the game with a break on every function in the
        background (Stop keeps nothing of the run); `clear` forgets the saved one."""
        from .. import function_trace
        if request.method == "GET":
            with net.progress.view():
                saved = function_trace.view(net, slug)
            return {**saved, "job": jobs.active(("function-trace",), project=slug)}
        if data.get("clear"):
            with net.progress.view():
                function_trace.clear(net, slug)
            return {"ok": True}
        try:
            vis = int(data.get("vis") or 3600)
        except (TypeError, ValueError):
            raise NetworkError("How far to run is a number of VIs (60 a second)") from None
        text, scenes = str(data.get("input") or "")[:20000], str(data.get("scenes") or "")[:2000]
        function_trace.parse_scenes(scenes, vis, text)  # (a mistake in them is said now, not by the job)
        with jobs._lock:
            if (running := jobs.active(("function-trace",), project=slug)):  # a second click follows the run
                return {"job": running["id"]}
            return {"job": jobs.start("function-trace", lambda log: function_trace.run_trace(
                net, slug, vis, text, scenes, bool(data.get("expansion_pak")), log), project=slug,
                cancel_message="Tracing stopped; nothing was kept.")}

    def p_picture_check(slug, request, data):
        """Check pictures: the port's pictures against the console's at chosen graphics tasks (app/picture_check.py),
        in the background; Stop keeps nothing of the run."""
        from .. import picture_check
        try:
            tasks = int(data.get("tasks") or 6000)
            tolerance = int(data.get("tolerance") if data.get("tolerance") not in (None, "") else picture_check.TOLERANCE)
        except (TypeError, ValueError):
            raise NetworkError("How far to run and the tolerance are numbers") from None
        if not 700 <= tasks <= 60000:
            raise NetworkError("Run the game for 700 to 60,000 of its frames (graphics tasks)")
        if not 0 <= tolerance <= 8:
            raise NetworkError("The tolerance is 0 to 8 pixels")
        text = str(data.get("input") or "")[:20000]
        pace = data.get("pace") is not False
        lockstep = bool(data.get("lockstep"))
        with jobs._lock:
            if (running := jobs.active(("picture-check",), project=slug)):  # a second click follows the run: two would clear each other's folder
                return {"job": running["id"]}
            return {"job": jobs.start("picture-check", lambda log: picture_check.check(net, slug, tasks, text, tolerance, pace, lockstep, bool(data.get("dev_boot")), log=log),
                                      project=slug)}

    def p_picture_options(slug, request, data):
        """The Check pictures settings kept per project (app/picture_check.py `options`)."""
        from .. import picture_check
        return {"options": picture_check.options(net, slug, data if request.method == "POST" else None)}

    def p_byte_order_check(slug, request, data):
        """Check byte order: the instrumented port played with a scripted controller, the lines that read bytes written
        at another size listed (port/byte_order_build.py), in the background; Stop ends the run."""
        from pathlib import Path

        from ...port import byte_order, byte_order_build
        if request.method == "GET":  # the last run's findings, for the drawer and the port-fix agents' queue
            return byte_order.summary(Path(net.project_row(slug, sync=False)["root"])) or {"findings": []}
        try:
            seconds = int(data.get("seconds") or 60)
        except (TypeError, ValueError):
            raise NetworkError("How long to run is a number of seconds") from None
        if not 5 <= seconds <= 600:
            raise NetworkError("Run the game for 5 to 600 seconds")
        text = str(data.get("input") or "")[:20000]
        with jobs._lock:
            if (running := jobs.active(("byte-order-check",), project=slug)):  # a second click follows the run
                return {"job": running["id"]}
            return {"job": jobs.start("byte-order-check", lambda log: byte_order_build.check(
                net, slug, seconds=seconds, input=text, log=log), project=slug)}

    def p_state_check(slug, request, data):
        """Check state: the first frame, object and field where the port's game state differs from the console's
        (app/state_check.py), in the background; Stop keeps nothing of the run."""
        from .. import state_check
        try:
            tasks = int(data.get("tasks") or 6000)
        except (TypeError, ValueError):
            raise NetworkError("How far to run is a number of frames") from None
        if not 700 <= tasks <= 60000:
            raise NetworkError("Run the game for 700 to 60,000 of its frames (graphics tasks)")
        text = str(data.get("input") or "")[:20000]
        regions = str(data.get("regions") or "")[:20000]
        pointers = bool(data.get("pointers"))
        with jobs._lock:
            if (running := jobs.active(("state-check",), project=slug)):
                return {"job": running["id"]}
            return {"job": jobs.start("state-check", lambda log: state_check.check(net, slug, tasks, text, regions, pointers, bool(data.get("dev_boot")), log=log),
                                      project=slug)}

    def p_sound_check(slug, request, data):
        """Check sound: the first moment and kind of difference between the port's sound and the console's
        (app/sound_check.py), in the background; Stop keeps nothing of the run."""
        from .. import sound_check
        try:
            tasks = int(data.get("tasks") or 6000)
        except (TypeError, ValueError):
            raise NetworkError("How far to run is a number of frames") from None
        if not 700 <= tasks <= 60000:
            raise NetworkError("Run the game for 700 to 60,000 of its frames (graphics tasks)")
        text = str(data.get("input") or "")[:20000]
        align = data.get("align") is not False
        with jobs._lock:
            if (running := jobs.active(("sound-check",), project=slug)):
                return {"job": running["id"]}
            return {"job": jobs.start("sound-check", lambda log: sound_check.check(net, slug, tasks, text, align, bool(data.get("dev_boot")), log=log),
                                      project=slug)}

    def g_sound_clip(slug, request, data):
        """One listening clip of the last Check sound (the console's or the port's, a second or two around a difference), as a data URL."""
        import base64

        from .. import sound_check
        with net.progress.view():
            root = Path(net.project_row(slug)["root"])
        path = sound_check.clip_path(root, request.query_params.get("clip", ""), request.query_params.get("side", ""))
        if path is None:
            raise NetworkError("That clip isn't kept any more: run Check sound again")
        return {"url": "data:audio/wav;base64," + base64.b64encode(path.read_bytes()).decode()}

    def g_picture_image(slug, request, data):
        """One side-by-side picture of the last Check pictures (the console's, the port's, their difference x4), as a data URL."""
        import base64

        from .. import picture_check
        with net.progress.view():
            root = Path(net.project_row(slug)["root"])
        path = picture_check.image_path(root, request.query_params.get("file", ""))
        if path is None:
            raise NetworkError("That picture isn't kept any more: run Check pictures again")
        return {"url": "data:image/png;base64," + base64.b64encode(path.read_bytes()).decode()}

    def p_shiftability_check(slug, request, data):
        """Check shiftability: rebuild with padded sections and compare emulator frames against the original ROM."""
        from .. import shiftability_check
        delta = shiftability_check.normalize_delta(
            data.get("delta") if data.get("delta") not in (None, "") else shiftability_check.DEFAULT_DELTA
        )
        sections = shiftability_check.normalize_sections(data.get("sections"))
        try:
            tasks = int(data.get("tasks") or shiftability_check.DEFAULT_TASKS)
            tolerance = int(data.get("tolerance") if data.get("tolerance") not in (None, "") else shiftability_check.TOLERANCE)
        except (TypeError, ValueError):
            raise NetworkError("How far to run and the tolerance are numbers") from None
        if not 700 <= tasks <= 60000:
            raise NetworkError("Run the game for 700 to 60,000 of its frames (graphics tasks)")
        if not 0 <= tolerance <= 8:
            raise NetworkError("The tolerance is 0 to 8 pixels")
        text = str(data.get("input") or "")[:20000]
        bisect = bool(data.get("bisect"))
        with jobs._lock:
            if (running := jobs.active(("shiftability-check",), project=slug)):
                return {"job": running["id"]}
            return {"job": jobs.start(
                "shiftability-check",
                lambda log: shiftability_check.check(
                    net, slug, delta=delta, sections=sections, tasks=tasks, inputs=text, tolerance=tolerance,
                    bisect=bisect, log=log,
                ),
                project=slug,
            )}

    def g_shiftability_image(slug, request, data):
        """One side-by-side picture of the last Check shiftability, as a data URL."""
        import base64

        from .. import shiftability_check
        with net.progress.view():
            root = Path(net.project_row(slug)["root"])
        path = shiftability_check.image_path(root, request.query_params.get("file", ""))
        if path is None:
            raise NetworkError("That picture isn't kept any more: run Check shiftability again")
        return {"url": "data:image/png;base64," + base64.b64encode(path.read_bytes()).decode()}

    def p_screenshot_sheet(slug, request, data):
        """Capture a grid contact sheet of frames from the PC/Wasm port (port/screenshot_sheet.py)."""
        from ...port import screenshot_sheet
        settings = screenshot_sheet.normalize_settings(
            data.get("count"), data.get("interval"), data.get("cols"), data.get("input", "")
        )
        with jobs._lock:
            if (running := jobs.active(("screenshot-sheet",), project=slug)):
                return {"job": running["id"]}
            return {"job": jobs.start(
                "screenshot-sheet",
                lambda log: screenshot_sheet.capture(
                    net, slug, count=settings["count"], interval=settings["interval"],
                    cols=settings["cols"], inputs=settings["input"], log=log,
                ),
                project=slug,
            )}

    def g_screenshot_sheet_image(slug, request, data):
        """The last captured screenshot sheet PNG as a data URL."""
        import base64

        from ...port import screenshot_sheet
        with net.progress.view():
            root = Path(net.project_row(slug)["root"])
        path = screenshot_sheet.sheet_path(root)
        if path is None:
            raise NetworkError("No screenshot sheet has been captured yet.")
        return {"url": "data:image/png;base64," + base64.b64encode(path.read_bytes()).decode()}

    def g_port_readiness(slug, request, data):
        """What stands between the game and a port, and its Play build: still building (the job, for the panel to
        follow again after navigating away) or running (its address)."""
        from ...port.readiness import readiness
        from ...port.wasm import play
        from .. import view_cache
        proj = net.project_row(slug)
        # The tab asks for its last saved report first so it opens at once, then for a fresh one (#cache).
        if request.query_params.get("cached"):
            report = view_cache.load(net, proj, "port-readiness") or {"cache_miss": True}
        else:
            report = readiness(net, slug)
            view_cache.save(net, proj, "port-readiness", report)
        running_view = play.running_result(slug)
        report["play"] = {"job": jobs.active(("play",), project=slug), "url": running_view["url"] if running_view else None,
                          "recording": running_view.get("recording") if running_view else None,
                          "replaying": running_view.get("replaying") if running_view else None,
                          "export_job": jobs.active(("play-export",), project=slug),
                          "behaviour_job": jobs.active(("behaviour-check",), project=slug),
                          "trace_job": jobs.active(("function-trace",), project=slug),
                          "render_scan_job": jobs.active(("render-scan",), project=slug),
                          "render_selftest_job": jobs.active(("render-selftest",), project=slug),
                          "pictures_job": jobs.active(("picture-check",), project=slug),
                          "byte_order_job": jobs.active(("byte-order-check",), project=slug),
                          "state_job": jobs.active(("state-check",), project=slug),
                          "sound_job": jobs.active(("sound-check",), project=slug),
                          "shiftability_job": jobs.active(("shiftability-check",), project=slug),
                          "screenshot_sheet_job": jobs.active(("screenshot-sheet",), project=slug)}
        return report

    def p_playthrough(slug, request, data):
        from ...port import dev_boot, playthrough
        if request.method == "DELETE":
            pid = request.query_params.get("id") or playthrough.DEFAULT_ID
            return playthrough.reset(net, slug, pid)
        if request.method == "POST":
            action = str((data or {}).get("action") or "").strip().lower()
            if action == "create":
                created = playthrough.create(
                    net, slug, str((data or {}).get("name") or ""),
                    base_id=str((data or {}).get("base_id") or ""),
                    dev_boot=bool((data or {}).get("dev_boot", False)),
                )
                return {"playthrough": created, "playthroughs": playthrough.list_playthroughs(net, slug)}
            if action == "rename":
                renamed = playthrough.rename(
                    net, slug, str((data or {}).get("id") or playthrough.DEFAULT_ID),
                    str((data or {}).get("name") or ""),
                )
                return {"playthrough": renamed, "playthroughs": playthrough.list_playthroughs(net, slug)}
            raise NetworkError("action must be 'create' or 'rename'")
        pid = request.query_params.get("id") or playthrough.DEFAULT_ID
        items = playthrough.list_playthroughs(net, slug)
        active = playthrough.read(net, slug, pid)
        recipe = dev_boot.read(net, slug).get("recipe")
        return {
            **active,
            "playthroughs": items,
            "has_dev_boot": bool(recipe),
            "dev_boot_state": str(recipe.get("state") or "") if recipe else "",
        }

    def p_rom_explorer(slug, request, data):
        with net.progress.view():
            return rom_explorer_request(slug,request,data)

    def rom_explorer_request(slug, request, data):
        from .. import rom_explorer
        if request.method == 'GET':
            q = request.query_params
            if q.get('view') == 'status':return rom_explorer.status(net,slug,jobs)
            if q.get('region'):return rom_explorer.detail(net,slug,q['region'],q.get('image_hash',''))
            from .. import view_cache
            proj=net.project_row(slug)
            if q.get('cached'):return view_cache.load(net,proj,'rom-explorer') or {'cache_miss':True}
            result=rom_explorer.listing(net,slug)
            view_cache.save(net,proj,'rom-explorer',result)
            return result
        scene = rom_explorer.scene_request(data.get('scene'))
        # Reserve discovery and start atomically: double clicks and two windows
        # must attach to the same project job rather than launch duplicate scans.
        with jobs._lock:
            active = jobs.active(('rom-explorer',), project=slug)
            if active and scene is None:return {'job':active['id']}
            return {'job':jobs.start('rom-explorer',lambda log:rom_explorer.run(net,slug,log) if scene is None
                                     else rom_explorer.run(net,slug,log,scene),project=slug,
                                     cancel_message='ROM scan stopped. The previous completed map and notes are retained.')}

    def p_rom_annotation(slug, request, data):
        from ..rom_explorer import annotate
        with net.progress.view():
            return annotate(net,slug,data)

    def p_rom_preview(slug, request, data):
        from ..rom_explorer import asset_preview
        with net.progress.view():return asset_preview(net,slug,data)

    def p_rom_inspect(slug, request, data):
        from ..rom_explorer import asset_inspect
        with net.progress.view():return asset_inspect(net,slug,data)

    def p_asset_discovery(slug,request,data):
        from .. import asset_agents
        with net.progress.view():
            if request.method=='GET':
                if request.query_params.get('view')=='activity':
                    net.project_row(slug)
                    with jobs._lock:
                        job=next((job for job in reversed(list(jobs.jobs.values())) if job['kind']=='Create asset discovery agents' and job.get('activity_project')==slug),None)
                        return {'creation_job':{key:job[key] for key in ('id','state','progress','error') if key in job} if job else None}
                if request.query_params.get('finding'):return asset_agents.review(net,slug,request.query_params['finding'])
                return asset_agents.status(net,slug,manager,request.query_params.get('page',0))
            action=data.get('action')
            if action in ('prepare','resume'):
                return {'run':asset_agents.prepare(net,slug,data.get('scope'),data.get('run',''),resume=action=='resume')}
            if action=='stop':
                with jobs._lock:creating=[job['id'] for job in jobs.jobs.values() if job['kind']=='Create asset discovery agents' and job['state']=='running' and job.get('activity_project')==slug]
                for identity in creating:jobs.cancel(identity)
                return asset_agents.stop(net,slug,manager)
            if action in ('accept','reject','similar'):
                return asset_agents.review(net,slug,data.get('finding'),action,data.get('edits'),data.get('annotation_version',''),data.get('feedback',''))
            raise NetworkError('Choose a discovery pass or proposal review action.')

    def p_rom_loaders(slug, request, data):
        from ..rom_explorer import loader_contracts
        with net.progress.view():return loader_contracts(net,slug,data if request.method=='POST' else None)

    def p_code_audit(slug, request, data):
        from .. import rom_gap_audit
        kinds = ('code-audit', 'code-audit-full')
        if request.method == 'GET':
            return {'job':jobs.active(kinds,project=slug)}
        full_scan = data.get('full_scan', False)
        if not isinstance(full_scan, bool):
            raise NetworkError('Choose whether to run the full code audit.')
        with jobs._lock:
            active = jobs.active(kinds,project=slug)
            if active and (not full_scan or active['kind'] == 'code-audit-full'):
                return {'job':active['id']}
            predecessor = active['id'] if active else None

            def work(log):
                if predecessor:
                    log('Waiting for the current coverage scan before starting the full scan.')
                    while True:
                        log.check_cancel()
                        with jobs._lock:
                            waiting = jobs.jobs.get(predecessor,{}).get('state') == 'running'
                        if not waiting:
                            break
                        time.sleep(.25)
                return rom_gap_audit.run(net,slug,log,full_scan=full_scan)

            return {'job':jobs.start('code-audit-full' if full_scan else 'code-audit',work,
                                     project=slug,cancel_message='Code audit stopped.')}

    def p_missed_functions(slug, request, data):
        if request.method == 'GET':
            return {'job': jobs.active(('missed-functions',), project=slug)}
        with jobs._lock:
            if active := jobs.active(('missed-functions',), project=slug):
                return {'job': active['id']}
            accept = bool(data.get('accept_called'))
            return {'job': jobs.start('missed-functions', lambda log: net.find_missed_functions(slug, log, accept_called=accept),
                                      project=slug, cancel_message='Finding missed functions stopped.')}

    def donor_recovery(slug, request, data):
        from .. import donor_reanalysis

        kinds = ('donor-code-preview', 'donor-code-apply')
        if request.method == 'GET':
            if job := jobs.active(kinds, project=slug):
                return {'job': job}
            return {'donors': donor_reanalysis.donors(net, slug)}
        action = data.get('action')
        donor = data.get('donor')
        if action == 'preview':
            work = lambda log: donor_reanalysis.preview(net, slug, donor, log)
        elif action == 'apply':
            work = lambda log: donor_reanalysis.apply(net, slug, donor, data.get('token'), log,
                                                      include_overlays=data.get('include_overlays') is True)
        else:
            raise NetworkError('Choose Preview or Add verified functions.')
        with jobs._lock:
            if active := jobs.active(kinds, project=slug):
                return {'job': active['id'], 'kind': active['kind']}
            kind = 'donor-code-' + action
            job = jobs.start(kind, work, project=slug, cancel_message='Donor recovery stopped.')
            return {'job': job, 'kind': kind}

    def p_recover_code(slug, request, data):
        from ..reviewed_code import run
        return {"job":jobs.start('reviewed-code-recovery',lambda log:run(net,slug,data.get('changes'),log))}

    def g_code_audit(slug, request, data):
        from ..code_audit_reviews import page
        try:number=int(request.query_params.get('page','0'))
        except ValueError:raise NetworkError('Choose a valid code-audit page.')
        return page(net,net.project_row(slug)['id'],number,request.query_params.get('show_reviewed')=='1')

    def p_code_audit_review(slug, request, data):
        from ..code_audit_reviews import review
        return review(net,slug,data.get('review_id'),data.get('state'),data.get('notes',''),compact=data.get('compact') is True)

    reimport_lock = threading.RLock()

    def active_reimport(slug):
        with jobs._lock:
            return next((j['id'] for j in jobs.jobs.values() if j['kind']=='reimport'
                         and j.get('activity_project')==slug and j['state']=='running'),None)

    def p_reimport(slug, request, data):
        from ..reimport_source import stored
        if request.method=='GET':
            with jobs._lock:
                latest=next((j for j in reversed(list(jobs.jobs.values())) if j['kind']=='reimport'
                             and j.get('activity_project')==slug),None)
                snapshot={'job':latest['id'],'state':latest['state']} if latest else {'job':None}
            if snapshot.get('state')=='running':return snapshot
            try:
                path=stored(net,slug)
                return {**snapshot,'available':True,'name':path.name}
            except (NetworkError,OSError,ValueError) as error:
                return {**snapshot,'available':False,'reason':str(error)}
        # Admit before opening the operational project: a saved-code check
        # can hold that gate for minutes, and the request still needs a job ID.
        with reimport_lock:
            if identity:=active_reimport(slug):return {'job':identity}
            if slug in net.rooms or slug in net.links:
                raise NetworkError("leave the shared room before reimporting this game")
            return {'job':jobs.start('reimport', lambda log:start_reimport(slug,data,log), project=slug,
                                     cancel_message='Reimport stopped. Completed saved work is retained.')}

    def start_reimport(slug, data, log):
        from ..reimport_source import stored
        # The original import already confirmed ownership. Validation and
        # project synchronization can wait, but cancellation must prevent a
        # queued request from stopping helpers or changing the project.
        log.progress(dict(phase='Waiting for the project to become available'))
        log.check_cancel()
        path = hostenv.local_path(str(data['path'])) if data.get('path') else stored(net,slug)
        log.check_cancel()
        if not path.is_file():raise NetworkError("Choose a game file to reimport.")
        proj = net.project_row(slug)
        log.check_cancel()
        cfg = json.loads(proj["config"])
        fork = bool(net.fork_slug(slug))
        if cfg.get("kind") != "rom" and not (fork and net.forks.overview(slug).get("reimports")):
            raise NetworkError("only ROM projects, and projects started from scratch on a console that can analyse them "
                               "again (PC, Xbox 360), can be reimported")
        if slug in net.rooms or slug in net.links:
            raise NetworkError("leave the shared room before reimporting this game")
        if consoles.identify(path).id != consoles.of(cfg).id:
            raise NetworkError("choose a game for the same console as this project")
        # A running compiler survey reads the functions this replaces: stopped, and none starts until the reimport ends.
        log.progress(dict(phase='Stopping the compiler survey'))
        with net.survey_runs.pause(slug, log.check_cancel), \
                net.filecompilers.survey_runs.pause(slug, log.check_cancel):
            log.progress(dict(phase='Reimporting the game'))
            log.check_cancel()
            manager.stop_project(slug)
            log.check_cancel()
            net.stop_autopilot(slug)
            log.check_cancel()
            net.twins.stop(slug)
            log.check_cancel()
            net.permuter.stop(slug)
            log.check_cancel()
            if fork:
                return net.forks.reimport(slug, path, log=log)
            result = net.reimport_rom(slug, path, confirmed=True, name=path.name, log=log)
            # Like a first import: matches others published for this ROM on decompile.wtf, each judged here. Matched
            # functions are skipped, so it only adds what the replaced split lost or never had. A page that is down or
            # a function without a verdict never fails a reimport that already succeeded.
            from .. import public_progress
            try:
                log.check_cancel()
                public_progress.adopt(net, app.home, slug, log)
            except (NetworkError, toolchains.ToolchainError) as error:
                log(f"Couldn't apply matches from the page: {error}")
            return result

    compiler_maintenance = {}
    compiler_maintenance_lock = threading.Lock()

    def p_compilermap(slug, request, data):
        """The compiler answer (GET): which compiler built the game, and its parts; the app checks by itself when the
        answer is old. POST: check again now (the survey and the applied ranges)."""
        if request.method == 'GET' and request.query_params.get('view') == 'comparison':
            active = compiler_comparison(slug)
            return {'job':active['id'], **active} if active else {'job':None}
        if request.method == "POST" and data.get("all_installed"):
            with net.progress.view():
                fork=net.fork_slug(slug)
            if fork:
                raise NetworkError("This comparison currently needs a ROM-mode project.")
            if type(data.get("auto_apply", False)) is not bool:
                raise NetworkError("Auto-apply must be true or false.")
            if type(data.get("apply_matches", False)) is not bool:
                raise NetworkError("Apply matches must be true or false.")
            scope = {'slug':slug, 'function':str(data.get('function') or ''),
                     'untested_only':bool(data.get('untested_only', True)), 'flags_only':bool(data.get('flags_only', False)),
                     'used_profiles_only':bool(data.get('used_profiles_only', False)), 'auto_apply':data.get('auto_apply', False),
                     'apply_matches':data.get('apply_matches', False)}
            with jobs._lock:
                active = compiler_comparison(slug)
                if active and active['state'] == 'running':return {'job':active['id'], **active}
                job = jobs.start("installed compilers", lambda log: net.run_compiler_comparison(
                    slug, log=log, **{key:value for key,value in scope.items() if key != 'slug'}),
                    cancel_message="Compiler comparison stopped. Completed results are saved.")
                jobs.jobs[job]['scope'] = scope
                jobs.jobs[job].setdefault('progress', {'phase':'preparation', 'stage':'Starting compiler comparison'})
                compiler_comparisons[slug] = job
                return {'job':job}
        if request.method == 'POST':
            return net.compiler_answer(slug, check_now=True)
        project = net.store.one('SELECT id FROM projects WHERE slug=?', slug)
        version = net.project_store(slug).read_version('inputs', project['id'] if project else None)
        with compiler_maintenance_lock:
            previous = compiler_maintenance.get(slug)
            if previous is None or (not previous['running'] and (previous['version'] != version or time.monotonic()-previous['at'] > 60)):
                state = {'version': version, 'at': time.monotonic(), 'running': True}
                compiler_maintenance[slug] = state
                def maintain():
                    try:
                        patiently(lambda: net.compiler_answer(slug), what='the compiler checks\' project metadata')
                    except ReadPending:
                        # Another thread is still building the rows these checks read (read_cache's single-flight
                        # wait): only timing, so not an error. The next look at the panel starts the checks again.
                        jobs.logger.info('Automatic compiler checks for %s wait for shared metadata; retrying later', slug)
                        state['at'] = 0
                    except Exception:
                        jobs.logger.exception('Automatic compiler checks failed for %s', slug)
                    finally:
                        with compiler_maintenance_lock:
                            state['running'] = False
                threading.Thread(target=maintain, daemon=True, name=f'compiler-status-{slug}').start()
        return net.compiler_answer(slug, display_only=True)

    def p_verification(slug, request, data):
        if data.get("paused"):
            net.progress.pause(slug)
        else:
            net.progress.resume(slug)
            def verify(log):
                with net.progress.explicit():
                    return net.progress.sync(slug, force=True, logger=log)
            jobs.start("saved progress verification", verify)
        return {"ok": True}

    def p_open(slug, request, data):
        if app.web_login and not secrets.compare_digest(window.request_token(request), app.secret):
            return {'ok':False, 'message':'Project folder on the server: '+str(net.project_row(slug)['root'])}
        project = net.project_row(slug)
        root = Path(project["root"]).resolve()
        if data.get('original'):
            reference = json.loads(project['config']).get('rom_reference') or {}
            checkout = reference.get('checkout')
            if not isinstance(checkout, str) or not checkout:
                return {'ok':False, 'message':'This project has no original public checkout.'}
            original = Path(checkout).resolve()
            if original not in root.parents or not original.is_dir():
                return {'ok':False, 'message':'The original public checkout is unavailable.'}
            root = original
        why = hostenv.open_folder(root)
        return {"ok": why is None, "message": why}

    def p_delete(slug, request, data):
        manager.forget_project(slug)  # (it stopped every project's helpers)
        proj = net.project_row(slug)
        net.knowledge.forget(slug)
        from .. import manual_mcp
        for connection in list(manual_mcp.connections(settings)):
            if connection['slug'] == slug:
                manual_mcp.revoke(net, settings, connection['id'])
        net.remove_project(slug)
        settings.data['manual_mcp'] = [c for c in manual_mcp.connections(settings) if c['slug'] != slug]
        settings.save()
        if data.get("files"):
            shutil.rmtree(proj["root"], ignore_errors=True)
        if settings.data.get("last_project") == slug:
            settings.data["last_project"] = None
            settings.save()
        return {"ok": True}

    def function_attempt(slug, name):
        with jobs._lock:
            job = next((j for j in reversed(jobs.jobs.values()) if j['kind']=='function-attempt'
                        and j['state']=='running' and j.get('scope')=={'slug':slug,'function':name}), None)
            return {k:job[k] for k in ('id','state','progress','scope') if k in job} if job else None

    def g_try_status(slug, request, data):
        active = function_attempt(slug, request.query_params.get('name',''))
        return {'job':active['id'], **active} if active else {'job':None}

    def p_try(slug, request, data):
        """You, editing a function in the GUI: judged like an agent's attempt (and credited to "you")."""
        def run(log=None):
            from ...attempt_status import watch
            name = str(data.get('name', ''))
            observer = watch(name, log.progress) if log is not None else nullcontext()
            with observer, net.progress.foreground():
                agent, _ = net.local_agent(_holder(data))
                res = net.attempt(agent, name, str(data.get("source", "")), slug, publish=False)
                return {"score": res["score"], "matched": res["matched"], "exact": res.get('exact',False),
                        "new_match": res.get('new_match',False), "adopted": res.get('adopted',False),
                        "text": res["text"][-4000:], "checks": res.get("checks", {})}
        import hashlib
        digest = hashlib.sha256(str(data.get('source','')).encode()).hexdigest()
        with jobs._lock:
            active = function_attempt(slug, str(data.get('name','')))
            if active:
                job = active['id']
                if jobs.jobs[job].get('source_sha256') != digest:
                    raise NetworkError('This function is already compiling another candidate. Wait for its result before submitting again.')
            else:
                job = jobs.start('function-attempt', run, project=slug)
                jobs.jobs[job]['scope'] = {'slug':slug,'function':str(data.get('name',''))}
                jobs.jobs[job]['source_sha256'] = digest
        if data.get('background'):return {'job':job}
        # Keep the existing synchronous API contract for CLIs. The server-owned job
        # remains visible if a caller times out or opens the function in the GUI.
        while True:
            with jobs._lock:
                snapshot = jobs.jobs[job]
                if snapshot['state']=='done':return snapshot['result']
                if snapshot['state']!='running':raise NetworkError(snapshot.get('error') or 'Attempt ended without a result.')
            time.sleep(.05)

    def _holder(data):
        """Who a CLI judges as: "you" (the window), or a named holder such as one match-function session
        ("claude-<id>"), so two sessions working at once each hold their own claim instead of sharing yours."""
        holder = str(data.get("holder") or "")
        if not holder:
            return "you"
        if len(holder) > 40 or not all(c.isalnum() or c in "-_." for c in holder):
            raise NetworkError("A holder is up to 40 letters, digits, '-', '_' or '.'.")
        return holder

    def p_claim(slug, request, data):
        """A CLI claims a function, as "you" or a named holder (_holder): the named one, or with no name an open
        function nobody holds, picked by `strategy` (random by default) and at most `max_insns` instructions when given,
        so parallel sessions never share one."""
        from ...network import claim_size_cap
        agent, _ = net.local_agent(_holder(data))
        name = str(data.get("name") or "") or None
        with claim_size_cap(data.get("max_insns")):
            fn = net.claim_row(agent, slug, name, str(data.get("strategy") or "random"))
        if fn is None:
            raise NetworkError("No open function is left to claim in this project.")
        return {"name": fn["name"], "holder": agent.name}

    def p_release(slug, request, data):
        agent, _ = net.local_agent(_holder(data))
        try:
            net.release(agent, str(data.get("name", "")), "", slug)
        except NetworkError:
            pass  # not yours (any more): nothing to give back
        return {"ok": True}

    def p_claim_handover(slug, request, data):
        agent, _ = net.local_agent('you')
        from ...release_receipts import current
        fn=net._function(str(data.get('name') or ''),slug)
        lease=current(net,fn,agent)
        if not lease:
            raise NetworkError(f"You don't hold a claim on {fn['name']}.")
        net.release(agent, fn['name'], '', slug, claim_token=lease)
        return {'ok': True}

    def p_recheck(slug, request, data):
        """Check again: the project looked at with what this version knows (Core.recheck), in the background."""
        return {"job": jobs.start("recheck", lambda log: {
            "said": net.recheck(slug, log=log) or "nothing to do on this computer, as the room's host checks the game"})}

    def p_set_aside(slug, request, data):
        """You set a function aside: no C makes it (Network.set_aside_by_you)."""
        net.set_aside_by_you(str(data.get("name", "")), slug, str(data.get("why", "")), library=data.get("library") is True)
        return {"ok": True}

    def p_source_folder(slug, request, data):
        """You file a function in a folder of the exported source (app/source_folders.py)."""
        from ..source_folders import set_folder
        return {"ok": True, "said": set_folder(net, slug, str(data.get("name", "")), str(data.get("folder", "")))}

    def p_reopen(slug, request, data):
        """You give a set-aside function back to the agents."""
        net.reopen(str(data.get("name", "")), slug)
        return {"ok": True}

    def p_instructions(slug, request, data):
        net.set_instructions(slug, str(data.get("text", "")))
        return net.overview(slug)

    def p_claim_order(slug, request, data):
        net.set_claim_order(slug, str(data.get("order", "")))
        return net.overview(slug)

    def p_routing_experiment(slug, request, data):
        from ... import routing_experiment

        budget = data.get('budget')
        if type(budget) is not int or not 0 <= budget <= routing_experiment.LIMIT:
            raise NetworkError(f'Choose a claim limit from 1 to {routing_experiment.LIMIT}, or stop the experiment.')
        proj = net.project_row(slug, sync=False)
        store = net.project_store(proj['id'])

        def change(cfg):
            current = cfg.get('routing_experiment') or {}
            counts = store.one('SELECT COUNT(*) AS used,SUM(ended_at IS NULL) AS pending '
                               'FROM claim_routing_experiments WHERE project_id=? AND run=?',
                               proj['id'], current['run']) if budget and current.get('enabled') else None
            routing_experiment.configure(cfg, budget, **dict(counts) if counts else {})

        net._update_cfg(slug, change, synchronize=False)
        with net.progress.view():
            return net.overview(slug)

    def p_title(slug, request, data):
        net.set_title(slug, str(data.get("title", "")))
        return net.overview(slug)

    def p_priority(slug, request, data):
        return {"priority": net.set_priority(slug, str(data.get("name", "")), bool(data.get("on", True)))}

    def p_scope(slug, request, data):
        """What the project covers ({scope: "game" | "program"}): kept in its manifest, then the project is measured
        again (a job: a big project takes a while), so its set-aside functions open to agents and count, or stop."""
        scope = str(data.get("scope", ""))
        if scope not in SCOPES:
            raise ValueError(f"a project covers the game's own code or the whole program, not {scope!r}")
        if not net.fork_slug(slug):
            raise ValueError("only projects started from scratch or forked have code set aside to choose for")

        def work(log):
            net.forks.set_scope(slug, scope, log=log)
            return net.overview(slug)
        return {"job": jobs.start("scope", work)}

    def p_unanalysed(slug, request, data):
        """Bring in the code the project's import left unanalysed (Console.unanalysed), once: a new analysis of that
        code alone (a job: it runs the console's analysis, Ghidra for some), then the project measured again."""
        if not net.fork_slug(slug):
            raise ValueError("only projects started from scratch have code a new analysis can bring in")

        def work(log):
            net.forks.analyse_unanalysed(slug, log=log)
            return net.overview(slug)
        return {"job": jobs.start("analysis", work)}

    def p_note(slug, request, data):
        """A note from you on a function (or the whole project): agents read notes when they claim it."""
        if data.get('action') == 'remove':
            proj = net._project(slug)
            fn = net._function(str(data.get('function', '')), slug)
            ids = data.get('ids')
            if not isinstance(ids, list) or not ids or len(ids) > 100 or any(type(i) is not int for i in ids):
                raise ValueError('Choose a note to remove.')
            with net.project_store(slug).tx() as db:
                db.executemany('DELETE FROM notes WHERE id=? AND project_id=? AND function_id=?',
                               [(i, proj['id'], fn['id']) for i in ids])
            return {'message': 'Note removed.'}
        agent, _ = net.local_agent("you")
        text = str(data.get("text", "")).strip()
        if not text:
            raise ValueError("write the note first")
        return {"message": net.add_note(agent, slug, text[:2000], str(data.get("function", "")) or None)}

    suggestion_jobs = {}

    def p_suggestion(slug, request, data):
        if data.get('action') == 'dismiss-all':
            from ..function_profile_suggestions import dismiss_all
            count = dismiss_all(net, slug, data.get('ids'))
            return {'dismissed':count, 'overview':net.overview(slug)}
        if data.get('action') == 'apply-all':
            from .. import suggestion_worker
            with jobs._lock:
                previous = suggestion_jobs.get((slug, 'all'))
                if previous and jobs.jobs.get(previous, {}).get('state') == 'running':
                    return {'job':previous}
                job = jobs.start('Apply waiting compiler suggestions', lambda log:suggestion_worker.accept_all(net, slug, log))
                suggestion_jobs[slug, 'all'] = job
                return {'job':job}
        if data.get("background") and data.get("action") == "apply":
            sid = int(data.get("id", 0))
            with jobs._lock:
                previous = suggestion_jobs.get((slug, sid))
                if previous and jobs.jobs.get(previous, {}).get('state') == 'running':
                    return {"job": previous}
                def apply_suggestion(log):
                    log("Checking the suggested settings. Existing matches must still match byte for byte.")
                    net.resolve_suggestion(slug, sid, True, log=log)
                    log.progress({'phase':'Saving project progress', 'done':0, 'total':1})
                    log("Saving project progress to disk.")
                    net.progress.sync(slug, force=True, logger=log)
                    log.progress({'phase':'Refreshing project results', 'done':0, 'total':1})
                    log("Refreshing project results.")
                    try:
                        return net.overview(slug)
                    except ReadPending:
                        # The settings are applied and saved; only the page's refresh waits for a busy view (an
                        # error report: the job failed after its work was done). The page reloads the overview.
                        log("Settings saved; the project view is still being prepared and refreshes shortly.")
                        return None
                job = jobs.start("Apply compiler suggestion", apply_suggestion)
                suggestion_jobs[slug, sid] = job
                return {"job": job}
        net.resolve_suggestion(slug, int(data.get("id", 0)), data.get("action") == "apply")
        return net.overview(slug)

    def p_boundary(slug, request, data):
        net.resolve_boundary(slug, int(data.get("id", 0)), data.get("action") == "apply")
        return net.overview(slug)

    def p_polish_checklist(slug, request, data):
        from .. import polish_checklist
        project_id = net.project_row(slug, sync=False)["id"]
        if request.method == "GET":
            return polish_checklist.read(net, project_id)
        return polish_checklist.save(net, project_id, data.get("selected"), data.get("name_format"))

    def p_source_preparation(slug, request, data):
        from .. import source_preparation
        from ..permute import State
        proj = net.project_row(slug)
        if request.method == "GET":
            return source_preparation.settings(net, proj)
        if data.get('action') == 'assembly-scan':
            from ..source_assembly import scan
            return {'candidates':scan(net,proj,source_preparation.settings(net,proj))}
        if data.get('action') == 'assembly-run':
            from ..source_assembly import run
            return {'job':jobs.start('source-assembly',lambda log:run(net,net.project_row(slug),source_preparation.settings(net,proj),log,retry=True))}
        if data.get('action') == 'queue-status':
            return net.source_queue.status(slug)
        if data.get('action') == 'queue-start':
            return net.source_queue.start(slug,data.get('include_assembly',False))
        if data.get('action') == 'queue-stop':
            return net.source_queue.stop(slug)
        if data.get('action') == 'analysis':
            from ..source_lead_analysis import listing
            return listing(net, proj)
        if data.get('action') == 'reject-lead':
            from ..source_lead_analysis import reject
            return reject(net,proj,str(data.get('id','')),data.get('reason',''))
        if data.get('action') == 'reviews':
            from ..prepared_evidence import listing
            return {'reviews': listing(net, proj)}
        if data.get('action') == 'recheck-exact':
            from ..prepared_evidence import recheck_exact
            return {'job': jobs.start('prepared-bundles', lambda log: recheck_exact(net,proj,log,data.get('limit',20)))}
        if data.get('action') == 'repair-export':
            from ..export_source_recovery import run
            names=data.get('functions',[])
            if not isinstance(names,list) or not 1<=len(names)<=20 or not all(isinstance(n,str) for n in names):
                raise ValueError('Choose between 1 and 20 matched functions for export repair.')
            return {'job':jobs.start('export-source-recovery',lambda log:run(net,proj,names,State(),log))}
        if data.get('action') == 'try-pair':
            from ..prepared_evidence import try_pair
            return {'job': jobs.start('prepared-pair', lambda log: try_pair(net, proj, str(data.get('function','')),
                    str(data.get('source','')), str(data.get('header','')), log, data.get('settings')))}
        if data.get('action') in {'apply-review','recheck-review'}:
            from ..prepared_evidence import apply
            key = str(data.get('id', ''))
            return {'job': jobs.start('prepared-bundle', lambda log: apply(net, proj, key, log, refresh=data.get('action')=='recheck-review'))}
        if data.get('action') not in (None, 'save', 'run'):
            raise ValueError('Choose save or run for source preparation.')
        if data.get('action') == 'run':
            def work(log):
                report = source_preparation.run(net.permuter, net.project_row(slug), State(), log)
                log(f"Prepared {report['tested']}: {report['improved']} improved, {report['matched']} matched.")
                return report
            return {'job': jobs.start('source-preparation', work)}
        return source_preparation.configure(net, proj, data)

    def p_deep_sweep(slug, request, data):
        sweeps = net.deep_sweeps
        if request.method == 'GET':
            view = request.query_params.get('view')
            if view == 'control':
                return sweeps.control(slug)
            if view == 'done':
                return sweeps.done_functions(slug)
            return sweeps.status(slug, full=request.query_params.get('full') == '1')
        action = data.get('action', 'start')
        if action == 'export-metrics':
            from ..metrics_export import save
            return save(slug, data.get('csv'))
        if action == 'stop':
            return sweeps.stop(slug)
        if action == 'reset-metrics':
            return sweeps.reset_metrics(slug)
        if action != 'start':
            raise ValueError('Choose start, stop, reset-metrics or export-metrics for the deep pass.')
        if not isinstance(data.get('repeat', False), bool):
            raise ValueError('Repeat must be true or false.')
        from ..deep_sweep import DEFAULT_VARIANTS
        all_repairs = data.get('all_repairs', True)
        minutes = data.get('minutes', None if all_repairs else 5)
        max_variants = data.get('max_variants', None if all_repairs else DEFAULT_VARIANTS)
        return sweeps.start(slug, minutes, max_variants, data.get('repeat', False),
                            data.get('threads', 0), data.get('compiler_profiles', 1), data.get('loop', True),
                            data.get('threads_per_function', 1), data.get('maximum_throughput', False), data.get('compile_slots', 0),
                            data.get('rank_candidates', False), data.get('function_order', 'smart'),
                            all_repairs=all_repairs, first_look=data.get('first_look', True))

    def p_function_notes(slug, request, data):
        from ..function_history import notes_page
        fn = net._function(request.query_params.get('name', ''), slug)
        return notes_page(net.project_store(fn['project_id']), fn, request.query_params.get('before'), net=net)

    from ..function_searches import Searches
    function_searches = net.function_searches = Searches(jobs)

    def p_function(slug, request, data):
        name = request.query_params.get("name", "")
        # The drawer loads name suggestions separately when its peers disclosure opens.
        # Do not delay the core function response by repeating that cross-project search.
        detail = (net.function_preview(slug, name) if request.query_params.get('quick') == '1'
                  else net.function_detail(slug, name, include_hints=False))
        claim = net.project_store(slug).one('SELECT c.agent_id FROM claims c JOIN functions f ON f.id=c.function_id JOIN projects p ON p.id=f.project_id '
                                             'WHERE p.slug=? AND f.name=? AND c.expires_at>?',slug,detail['name'],time.time())
        claim = net.store.one('SELECT name FROM agents WHERE id=?',claim['agent_id']) if claim else None
        detail['claim_owner'] = claim['name'] if claim else None
        detail['can_handover'] = bool(claim and claim['name'] == 'you')

        with jobs._lock:
            job = function_searches.get((slug, name)) or function_searches.get((slug, detail['name']))
            if job in jobs.jobs:
                detail['deep_job'] = job
        return detail

    def p_deep_permuter(slug, request, data):
        name = str(data.get('function') or '')
        minutes, variants = data.get('minutes', 30), data.get('max_variants', 100000)
        from .. import deep_profiles
        profiles = deep_profiles.validate(data.get('compiler_profiles', 1))
        from ..deep_parallel import validate_threads
        function_threads = validate_threads(data.get('threads_per_function', 1))
        from ..deep_throughput import options
        throughput = options(data.get('maximum_throughput', False), data.get('compile_slots', 0))
        return {'job': start_search(slug, name, minutes, variants, compiler_profiles=profiles,
                                    threads_per_function=function_threads, **throughput)}

    def start_search(slug, name, minutes, variants, **options):
        """One deep search per function, however it was asked for: a second ask joins the running one."""
        from .. import deep_permuter
        def run(log):
            # Source preparation can wait for a project check or compiler slot.
            # Publish the job first so the drawer can follow it or request Stop.
            log.progress({'phase': 'Preparing function'})
            deep_permuter.validate(net, slug, name, minutes, variants)
            log.check_cancel()
            return deep_permuter.run(net, slug, name, minutes, variants, log, **options)

        with jobs._lock:
            previous = function_searches.get((slug, name))
            if previous and jobs.jobs.get(previous, {}).get('state') == 'running':
                return previous
            deep_permuter.validate_limits(minutes, variants)
            job = jobs.start('deep-permuter', run, project=slug,
                             cancel_message='Deep permuter stopped. Verified improvements are saved.')
            jobs.jobs[job].update({'slug': slug, 'function': name})
            function_searches[slug, name] = job
            return job

    def p_deep_search(slug, request, data):
        """The function drawer's Deep permuter tab (upstream's deep-permuter.js): GET gives the running search and
        the last one, POST starts one with a time and a variant limit. The search is ours (deep_permuter.run) with its
        defaults: one compiler profile, one thread, the shared compile pool."""
        if request.method == 'GET':
            name = request.query_params.get('name', '')
            with jobs._lock:
                last = jobs.jobs.get(function_searches.get((slug, name)))
            return {'job': last['id'] if last and last['state'] == 'running' else None, 'last': last}
        # The older /api/permuter/function route spells these `function` and `max_variants`. Sending those here used to
        # start a search on function '' or silently cap it at 500 variants, so both spellings mean the same thing.
        name = data.get('name') or data.get('function') or ''
        variants = data.get('variants', data.get('max_variants', 500))
        return {'job': start_search(slug, str(name), data.get('minutes', 10), variants)}

    def p_finish_near(slug, request, data):
        from .. import finish_near
        seconds,attempts=data.get('seconds',120),data.get('attempts',128)
        finish_near.validate(net,slug,seconds,attempts)
        active=getattr(net,'_finish_near_jobs',{})
        net._finish_near_jobs=active
        previous=active.get(slug)
        if previous and jobs.jobs.get(previous,{}).get('state')=='running':return {'job':previous}
        active[slug]=jobs.start('finish-near',lambda log:finish_near.run(net,slug,seconds,attempts,log),
            cancel_message='Near-match pass stopped. Verified matches and pending search paths are saved.')
        return {'job':active[slug]}

    def p_offload(slug, request, data):
        """Deep Permuter → Cloud (offload.py): GET gives the worker's settings (never its token) and the running
        cloud run; POST {action: settings|test|start} saves them, checks the worker, or sends a share of the queue."""
        from .. import cloud_offload as offload
        active = net.__dict__.setdefault('_offload_jobs', {})
        if request.method == 'GET':
            with jobs._lock:
                last = jobs.jobs.get(active.get(slug))
            from .. import cloud_cost, cloud_setup
            return {'settings': offload.public_settings(net), 'target': cloud_setup.target(net), 'cost': cloud_cost.summary(net),
                    'supported': net.cfg(net.project_row(slug, sync=False)).get('kind') != 'fork',
                    'job': last['id'] if last and last['state'] == 'running' else None,
                    'setup_job': setup if (setup := getattr(net, '_offload_setup', None)) and jobs.jobs.get(setup, {}).get('state') == 'running' else None}
        action = data.get('action', 'start')
        if action == 'setup':  # one click: the worker on the user's own Google Cloud (cloud_setup.py)
            from .. import cloud_setup
            previous = getattr(net, '_offload_setup', None)
            if previous and jobs.jobs.get(previous, {}).get('state') == 'running':
                return {'job': previous}
            net._offload_setup = jobs.start('offload-setup', lambda log: cloud_setup.run(net, log, 'run' if data.get('target') == 'run' else 'spot'),
                                            cancel_message='Setup stopped. Run it again to go on; it reuses what it made.')
            return {'job': net._offload_setup}
        if action == 'settings':
            return {'settings': offload.save_settings(net, data.get('url', ''), data.get('token'), data.get('parallel'))}
        if action == 'test':
            current = offload.settings(net)
            if not current['url'] or not current['token']:
                raise NetworkError("Set the offload worker's address and token first.")
            from .. import cloud_setup
            if cloud_setup.target(net) == 'spot':
                return {'health': {'version': 'spot VM (started before each run)'}}
            return {'health': offload.Client(current['url'], current['token']).health()}
        if action != 'start':
            raise ValueError('Choose settings, test or start.')
        percent, minutes, variants = data.get('percent', 25), data.get('minutes', 10), data.get('variants', 500)
        options, hours = data.get('options') if isinstance(data.get('options'), dict) else {}, data.get('hours') or None
        offload.validate(net, slug, percent, minutes, variants, hours)
        previous = active.get(slug)
        if previous and jobs.jobs.get(previous, {}).get('state') == 'running':
            return {'job': previous}
        return {'job': offload.launch(net, jobs, slug, {'percent': percent, 'minutes': minutes, 'variants': variants,
                                                         'options': options, 'hours': hours})}

    def p_reconcile_matches(slug, request, data):
        from .. import match_reconciliation
        seconds,attempts=data.get('seconds'),data.get('attempts')
        match_reconciliation.validate(net,slug,seconds,attempts)
        active=getattr(net,'_finish_near_jobs',{})
        net._finish_near_jobs=active
        previous=active.get(slug)
        if previous and jobs.jobs.get(previous,{}).get('state')=='running':return {'job':previous}
        active[slug]=jobs.start('reconcile-matches',lambda log:match_reconciliation.run(net,slug,seconds,attempts,log),
            cancel_message='Saved-match recovery stopped. Freshly verified matches are saved.')
        return {'job':active[slug]}

    def p_permuter(slug, request, data):
        """Run free local permutations without starting a paid helper or the full autopilot."""
        net.project_row(slug)
        action = data.get("action", "start")
        if action not in {"start", "stop"}:
            raise ValueError("Choose start or stop for the permuter.")
        if action == "stop":
            net.permuter.stop(slug)
        else:
            net.permuter.start(slug)
        return {"permuter": net.permuter.status(slug)}

    draft_jobs = {}

    def p_attempt_history(slug, request, data):
        # (shared with the reader process, which may answer it for the window: window_reads.py)
        return window_reads.attempt_history(net,slug,request.query_params)
    mcp.custom_route('/api/attempt-history',methods=['GET'])(with_project(p_attempt_history))

    def p_machine_drafts(slug, request, data):
        from .. import draft_regeneration, draft_reports
        proj = net.project_row(slug)
        if request.method == 'GET':
            name = request.query_params.get('function')
            if name:
                fn = net._function(name, slug)
                return {'function':fn['name'], 'report':draft_reports.read(net,fn['id'],project_id=proj['id'])}
            if request.query_params.get('job'):
                # The panel asks only which run to follow when a project opens: reading every report is slow on a big game.
                return {'job':draft_jobs.get(slug)}
            rows = net.project_store(slug).all("SELECT value FROM settings WHERE key IN (SELECT ? || id FROM functions WHERE project_id=?)",
                                 draft_reports.PREFIX,proj['id'])
            reports = [json.loads(row['value']) for row in rows]
            return {'checked':len(reports), 'compiled':sum(bool(r.get('compiled')) for r in reports),
                    'failed':sum(not r.get('compiled',False) for r in reports), 'job':draft_jobs.get(slug)}
        include_all = data.get('include_all',False)
        if not isinstance(include_all,bool):
            raise ValueError('Include all unmatched functions must be true or false.')
        threads = data.get('threads',0)
        draft_regeneration.thread_count(threads)
        draft_regeneration.validate(net,slug)
        previous = draft_jobs.get(slug)
        if previous and jobs.jobs.get(previous,{}).get('state') == 'running':
            return {'job':previous}
        draft_jobs[slug] = jobs.start('Regenerate machine drafts',lambda log:draft_regeneration.run(net,slug,log,include_all=include_all,threads=threads),
                                     cancel_message='Draft refresh stopped. Completed drafts and verified attempts are saved.')
        return {'job':draft_jobs[slug]}

    def p_autopilot(slug, request, data):
        if data.get("action") == "stop":
            net.stop_autopilot(slug)
        else:
            net.start_autopilot(slug,foreground=True)
        return net.overview(slug)

    def p_cross_run(slug, request, data):
        from .. import maintenance_tasks
        from ..cross_game_progress import report
        from ..twins import Job

        with net.progress.view():
            net.project_row(slug)
        check = Job()
        check.promote()
        check.ordered.set()
        check.donor_workers, check.donor_maximum, check.donor_compile_slots = maintenance_tasks.donor_options(
            data.get('workers', 0), data.get('maximum_throughput', False), data.get('compile_slots', 0))
        donor_slug = str(data.get('donor_slug') or '').strip()
        if donor_slug and donor_slug == slug:
            raise ValueError('Choose another game to focus on.')
        check.donor_slug = donor_slug
        paused = None

        def work(log):
            nonlocal paused
            check.stop = log.cancel_event
            check.cross_report = log.progress
            with net.twins._lock:
                prior = net.twins.jobs.get(slug)
                ap = net.autopilots.get(slug)
                if ap and ap['state'] == 'running' and not ap['stop'].is_set():
                    paused = ap
                    ap['_resume_after_search'] = True
                    ap['stop'].set()
                if prior and prior.state == 'running':
                    prior.stop.set()
            if ap and (finished := ap.get('_finished')) and not finished.is_set():
                report(check, 'Pausing Autopilot after in-flight work')
                finished.wait()
            if prior and prior.state == 'running':
                report(check, 'Waiting for the previous matching pass to stop')
                while prior.state == 'running':
                    time.sleep(.05)
            log.check_cancel()
            return maintenance_tasks.cross_game(net, slug, check, log)

        def cleanup(cancelled):
            with net.twins._lock:
                check.state = 'stopped' if cancelled else 'done'
                net.twins.manual_jobs.pop(slug, None)
                resume = paused and paused.pop('_resume_after_search', False)
            try:
                if resume and not getattr(jobs, 'closing', False):
                    net.start_autopilot(slug, paused.get('_workers'), foreground=paused['_foreground'].is_set())
            finally:
                net.cascades.wake()

        with net.twins._lock:
            if slug in net.twins.manual_jobs:
                raise ValueError('A search for matches from other games is already running.')
            net.twins.manual_jobs[slug] = check
            try:
                check.cross_job = jobs.start(
                    'cross-game', work, project=slug, cleanup=cleanup,
                    cancel_message='Cross-game check stopped. Verified matches and improvements are saved.')
            except Exception:
                net.twins.manual_jobs.pop(slug, None)
                raise
        return {'job': check.cross_job}

    def p_globals(slug, request, data):
        from ..globals_view import globals_list
        return globals_list(net, slug)

    def p_global_types(slug, request, data):
        from ..global_types import learn_project
        return learn_project(net, slug)

    def p_global_type(slug, request, data):
        from ..global_types import change_type
        name, c_type = str(data.get('name') or ''), str(data.get('type') or '')
        return {'job': jobs.start('Change global type', lambda log: change_type(net, slug, name, c_type, log), project=slug)}

    def p_global_users(slug, request, data):
        from ..globals_view import global_users
        return global_users(net, slug, request.query_params.get('name', ''))

    def p_global_description(slug, request, data):
        from ..globals_view import set_description
        name = str(data.get('name') or '')
        description = str(data.get('description') or '')
        polished = data.get('polished')
        if polished is not None and not isinstance(polished, bool):
            raise NetworkError("polished must be true or false")
        return set_description(net, slug, name, description, polished=polished)

    def p_variants(slug, request, data):
        from .. import variants
        if request.method == 'POST':
            action = data.get('action')
            if action == 'attach':
                return variants.attach(net, slug, data['other'], data['variant'], data.get('primary', 'default'))
            if action == 'detach':return variants.detach(net, slug, data['variant'])
            if action == 'bind':
                logical = variants.bind(net, slug, data['name'], data['instances'], data.get('logical'))
                return {'logical': logical}
            if action == 'publish':
                return {'job': variants.start_job(net, jobs, slug, 'Verify shared variant source',
                    lambda log: variants.publish(net, slug, data['logical'], data['source'], data.get('header', ''),
                                                 data.get('expected'), log=log))}
            if action == 'export':
                return {'job': variants.start_job(net, jobs, slug, 'Export variants', lambda log: net.export_rom(slug, log))}
            raise NetworkError('Choose attach, detach, bind, publish or export.')
        if request.query_params.get('view') == 'jobs':return {'jobs': variants.job_status(net, jobs, slug)}
        if request.query_params.get('view') == 'selector':
            own, group = variants.member(net, slug), variants.game(net, slug)
            return {'selected': own['variant'] if own else None, 'game': dict(group) if group else None,
                    'variants': [dict(row) for row in variants.members(net, slug)]}
        result = variants.status(net, slug)
        return result | {'jobs': variants.job_status(net, jobs, slug)}

    REGIONAL_JOBS = {'names': 'Names from another release', 'code': 'Code from another release'}

    def p_regional(slug, request, data):
        from .. import regional
        if request.method == 'POST':
            out = regional.link(net, slug, str(data.get('other') or '') or None)
        else:
            out = regional.status(net, slug, shared=request.query_params.get('shared') == '1')
        # The panel follows a job it didn't start too (a reload, another window, a restart of the page).
        return out | {'running': {key: regional_running(slug, kind) for key, kind in REGIONAL_JOBS.items()}}

    def regional_running(slug, kind):
        """The id of this project's running job of this kind, or None."""
        with jobs._lock:
            return next((j['id'] for j in jobs.jobs.values() if j['kind'] == kind and j['state'] == 'running'
                         and j.get('activity_project') == slug), None)

    def p_regional_names(slug, request, data):
        from .. import regional  # (the job checks the link: reading the project waits while it syncs)
        if regional_running(slug, REGIONAL_JOBS['names']):
            raise ValueError('Names are already coming over from the other release: its progress is in the panel.')
        return {'job': jobs.start(REGIONAL_JOBS['names'], lambda log: regional.bring_names(net, slug, log),
                                  cancel_message='Stopped. The names already checked and saved stay.')}

    def p_regional_code(slug, request, data):
        from .. import regional
        if regional_running(slug, REGIONAL_JOBS['code']):
            raise ValueError('The other release\'s code is already being tried: its progress is in the panel.')
        if (net.autopilot_status(slug) or {}).get('state') == 'running':
            raise ValueError('Autopilot is running and tries the other release\'s code itself. Wait for it to finish.')

        def work(log):
            from ..twins import Job
            log.progress(dict(phase='Reading this project and the linked release'))
            if not regional.linked(net, net.project_row(slug)):
                raise ValueError('Link this project with another release of the game first.')
            job = Job()
            job.stop = log.cancel_event
            return regional.transfer(net, slug, job, log)
        return {'job': jobs.start(REGIONAL_JOBS['code'], work,
                                  cancel_message='Stopped. Matches and polished functions found so far are saved.')}

    def p_sdk(slug, request, data):
        path = hostenv.local_path(str(data.get("path") or ""))
        corpus = str(data.get("corpus") or path.stem).strip()[:80]
        if not corpus:
            raise ValueError("give the SDK corpus a name and version")
        signatures = net.twins.import_sdk_objects(path, corpus)
        sources = 0
        if data.get('source_path'):
            from ..free_candidates import import_sources
            source_path = hostenv.local_path(str(data['source_path']))
            header = hostenv.local_path(str(data['header_path'])) if data.get('header_path') else None
            sources = import_sources(net, net.project_row(slug), corpus, source_path, header)
        return {"signatures": signatures, "sources": sources, "corpus": corpus}

    def p_cross_name(slug, request, data):
        old, new = str(data.get("function") or ""), str(data.get("name") or "")
        if new.startswith('func_'):
            raise ValueError('This is a generated function name. Keep the current name or choose a descriptive naming lead.')
        if data.get('peer_id'):
            from ..project_functions import listing
            peers = listing(net, slug, old)['rows']
            if not any(str(p['id']) == str(data['peer_id']) and p['name'] == new for p in peers):
                raise ValueError('That project function has changed or is no longer a naming lead. Refresh the table.')
        else:
            from ..sdk_identity import identify
            proj=net.project_row(slug);fn=net._function(old,slug)
            sdk=identify(net,proj,{},include_asm=True).get(fn['id'],{})
            sdk_name=sdk.get('names')==[new]
            if not sdk_name and not any(h["name"] == new and h["score"] == 1 and "unverified" not in h["kind"]
                       for h in net.twins.suggestions(slug, old, limit=100)):
                raise ValueError("that exact SDK or cross-game name is no longer suggested for this function")
        agent, _ = net.local_agent("you")
        def rename(log=None):
            publish = getattr(log, "progress", None)
            message = net.rename_symbol(agent, slug, old, new, "name selected from a cross-project naming lead",
                                        **({"progress": publish} if publish else {}))
            if message.startswith("❌"):
                raise NetworkError(message)
            return {"message": message}
        if data.get("background"):
            return {"job": jobs.start("Apply suggested name", rename)}
        return rename()

    def p_rename_function(slug, request, data):
        """A name the user typed, through the same checked rename helpers use (rename_symbol): until now only helpers
        could rename, so a user told to rename one of two clashing functions had no way to do it."""
        old, new = str(data.get("function") or "").strip(), str(data.get("name") or "").strip()
        if not old or not new:
            raise ValueError("Enter the function's new name.")
        if old == new:
            raise ValueError(f"{old} already has that name.")
        agent, _ = net.local_agent("you")
        def rename(log=None):
            publish = getattr(log, "progress", None)
            message = net.rename_symbol(agent, slug, old, new, "renamed by you",
                                        **({"progress": publish} if publish else {}))
            if message.startswith("❌"):
                raise NetworkError(message)
            return {"message": message}
        if data.get("background"):
            return {"job": jobs.start("Rename function", rename, project=slug)}
        return rename()

    def p_project_functions(slug, request, data):
        from ..project_functions import listing, name_hints
        function = str(request.query_params.get('function') or '')
        return {**listing(net, slug, function), 'name_hints': name_hints(net, slug, function)}

    def p_save(slug, request, data):
        """Save the project's work as plain files (app/saves.py): to its progress/ folder, or one the user picks."""
        return saves.save(net, slug, hostenv.local_path(data["folder"]) if data.get("folder") else None)

    def p_knowledge_verify(slug, request, data):
        return net.knowledge.request_verification(slug,int(data.get('id') or 0),list(manager.sessions.values()))

    def p_knowledge_profile(slug, request, data):
        if request.method == "POST":
            net.knowledge.move_to_profile(slug, data.get("ids"))
            return {"message": "Finding moved to Compiler profile evidence."}
        return net.knowledge.listing(slug, profile=True)

    def p_knowledge_merge(slug, request, data):
        net.knowledge.merge(slug, data.get("target"), data.get("sources"), data.get("text"),
                            profile=data.get("profile") is True)
        return {"message": "Findings merged with their votes and supporting examples."}

    def p_knowledge(slug, request, data):
        """What agents learned: GET lists it; POST accepts or rejects one ({id, accept}), or sets whether agreed
        knowledge is added by itself ({auto})."""
        if request.method == "POST":
            if "auto" in data:
                net.knowledge.set_auto(slug, bool(data["auto"]))
            else:
                net.knowledge.decide(slug, int(data.get("id") or 0), bool(data.get("accept")))
        return window_reads.knowledge(net, slug, request.query_params)  # (the reader's too: window_reads.py)

    def p_split_rom(slug, request, data):
        return {"message": net.split_rom_by_you(slug, str(data.get("name", "")), str(data.get("at", "")),
                                                str(data.get("new_name", "")))}

    def p_join_rom(slug, request, data):
        names = data.get("functions") or []
        if not isinstance(names, list) or not all(isinstance(name, str) for name in names):
            raise ValueError("functions must be a list of names")
        return {"message": net.join_rom_functions(slug, names, str(data.get("reason") or "operator boundary correction"))}

    def g_generation_metrics(slug,request,data):
        from ..repair_generation import measurements
        return measurements(net)

    routes = {
        "/api/rom-explorer/preview": (p_rom_preview,["POST"]),
        "/api/rom-explorer/loaders": (p_rom_loaders,["GET","POST"]),
        "/api/rom-explorer/discovery": (p_asset_discovery,["GET","POST"]),
        "/api/rom-explorer/inspect": (p_rom_inspect, ["POST"]),
        "/api/rom-explorer": (p_rom_explorer, ["GET", "POST"]),
        "/api/rom-explorer/annotation": (p_rom_annotation, ["POST"]),
        "/api/boundary-evidence": (g_boundary_evidence, ["GET"]),
        "/api/boundary-investigations": (g_boundary_investigations, ["GET"]),
        "/api/boundary-repairs": (p_boundary_repairs, ["GET", "POST"]),
        "/api/agent-proposals": (p_agent_proposals, ["GET", "POST"]),
        '/api/repair-generation-metrics': (g_generation_metrics, ['GET']),
        "/api/project": (p_overview, ["GET"]),
        "/api/split-rom": (p_split_rom, ["POST"]),
        "/api/join-rom": (p_join_rom, ["POST"]),
        "/api/knowledge/profile": (p_knowledge_profile, ["GET", "POST"]),
        "/api/knowledge/merge": (p_knowledge_merge, ["POST"]),
        "/api/knowledge/verify": (p_knowledge_verify, ["POST"]),
        "/api/knowledge": (p_knowledge, ["GET", "POST"]),
        "/api/modelcosts": (lambda s, r, d: manager.costs(s), ["GET"]),
        "/api/save": (p_save, ["POST"]),
        "/api/live": (p_live, ["GET"]),
        "/api/transcript": (p_transcript, ["GET", "POST"]),
        "/api/transcript/message": (p_transcript_message, ["POST"]),
        "/api/transcript/image": (g_transcript_image, ["GET"]),
        "/api/function": (p_function, ["GET"]),
        "/api/function-notes": (p_function_notes, ["GET"]),
        "/api/diff": (lambda s, r, d: net.function_diff(s, r.query_params.get("name", ""),
                                                        r.query_params.get("which", "latest")), ["GET"]),
        "/api/symbol-names": (p_symbol_names, ["POST"]),
        "/api/compiler": (p_compiler, ["POST"]),
        "/api/compiler/test-default": (p_compiler_default_test, ["POST"]),
        "/api/compiler/cleanup": (p_compiler_cleanup, ["POST"]),
        "/api/compiler/outliers": (p_compiler_outliers, ["GET", "POST"]),
        "/api/compiler/compare": (p_compiler_compare, ["POST"]),
        "/api/compiler/unverified": (p_unverified_profiles, ["GET", "POST"]), "/api/export": (p_export, ["POST"]),
        "/api/project-layout": (p_project_layout, ["POST"]), "/api/open": (p_open, ["POST"]),
        "/api/reimport": (p_reimport, ["GET", "POST"]), "/api/code-audit": (p_code_audit, ["GET", "POST"]),
        "/api/recover-code": (p_recover_code, ["POST"]), "/api/missed-functions": (p_missed_functions, ["GET", "POST"]),
        "/api/donor-code": (donor_recovery, ["GET", "POST"]),
        "/api/data-regions": (p_data_regions, ["GET", "POST"]),
        "/api/agent-reviews": (g_agent_reviews, ["GET"]), "/api/agent-review": (p_agent_review, ["POST"]),
        "/api/code-audit-results": (g_code_audit, ["GET"]), "/api/code-audit-review": (p_code_audit_review, ["POST"]),
        "/api/delete": (p_delete, ["POST"]),
        "/api/try/status": (g_try_status, ["GET"]),
        "/api/try": (p_try, ["POST"]), "/api/release": (p_release, ["POST"]), "/api/claim": (p_claim, ["POST"]), "/api/claim/handover": (p_claim_handover, ["POST"]), "/api/reopen": (p_reopen, ["POST"]), "/api/setaside": (p_set_aside, ["POST"]), "/api/source-folder": (p_source_folder, ["POST"]),
        "/api/recheck": (p_recheck, ["POST"]),
        "/api/finish-near": (p_finish_near, ["POST"]),
        "/api/permuter/offload": (p_offload, ["GET", "POST"]),
        "/api/reconcile-matches": (p_reconcile_matches, ["POST"]),
        "/api/permuter": (p_permuter, ["POST"]),
        "/api/permuter/pass": (p_deep_sweep, ["GET", "POST"]),
        "/api/permuter/function": (p_deep_permuter, ["POST"]),
        "/api/deep-permuter": (p_deep_search, ["GET", "POST"]),
        "/api/polishing-checklist": (p_polish_checklist, ["GET", "POST"]),
        "/api/source-preparation": (p_source_preparation, ["GET", "POST"]),
        "/api/drafts": (p_machine_drafts, ["GET", "POST"]), "/api/autopilot": (p_autopilot, ["POST"]), "/api/instructions": (p_instructions, ["POST"]), "/api/title": (p_title, ["POST"]),
        "/api/cross-game": (lambda s, r, d: {"results": net.twins.cross_game_results(s, all_matches=r.query_params.get("all_matches") == "1"),
                            "suggestions": net.twins.suggestions(s, r.query_params.get("function", ""))
                            if r.query_params.get("function") else []}, ["GET"]),
        "/api/sdk-signatures": (p_sdk, ["POST"]),
        "/api/cross-game/run": (p_cross_run, ["POST"]),
        "/api/variants": (p_variants, ["GET", "POST"]),
        "/api/globals": (p_globals, ["GET"]),
        "/api/global-users": (p_global_users, ["GET"]),
        "/api/global-types/learn": (p_global_types, ["POST"]),
        "/api/global-types/change": (p_global_type, ["POST"]),
        "/api/global-description": (p_global_description, ["POST"]),
        "/api/regional": (p_regional, ["GET", "POST"]),
        "/api/regional/names": (p_regional_names, ["POST"]),
        "/api/regional/code": (p_regional_code, ["POST"]),
        "/api/cross-game/name": (p_cross_name, ["POST"]),
        "/api/rename-function": (p_rename_function, ["POST"]),
        "/api/cross-game/functions": (p_project_functions, ["GET"]),
        "/api/claim-order": (p_claim_order, ["POST"]),
        "/api/routing-experiment": (p_routing_experiment, ["POST"]),
        "/api/priority": (p_priority, ["POST"]), "/api/note": (p_note, ["POST"]), "/api/scope": (p_scope, ["POST"]),
        "/api/unanalysed": (p_unanalysed, ["POST"]),
        "/api/suggestion": (p_suggestion, ["POST"]), "/api/boundary": (p_boundary, ["POST"]),
        "/api/agent-results": (lambda s,r,d: net.agent_results(s,r.query_params.get('agent',''),r.query_params.get('kind','matched'),int(r.query_params.get('before',0)),int(r.query_params.get('after',0))), ["GET"]),
        "/api/stats": (lambda s, r, d: window_reads.stats(net, s, r.query_params), ["GET"]),  # (window_reads.py)
        "/api/port-readiness": (g_port_readiness, ["GET"]),
        "/api/data-unit": (p_data_unit, ["GET", "POST"]),
        "/api/data-drafts": (p_data_drafts, ["POST"]),
        "/api/pc-compile": (p_pc_compile, ["POST"]),
        "/api/asset-map": (p_asset_map, ["POST"]),
        "/api/play": (p_play, ["POST"]),
        "/api/play-export": (p_play_export, ["POST"]),
        "/api/port-export-options": (port_export_options, ["GET", "POST"]),
        "/api/port-touch": (port_touch, ["GET", "POST"]),
        "/api/port-options": (port_options, ["GET", "POST"]),
        "/api/port-inspector": (port_inspector, ["GET", "POST"]),
        "/api/port-inspector-layout": (port_inspector_layout, ["POST"]),
        "/api/rename-calls": (p_rename_calls, ["POST"]),
        "/api/fix-calls": (p_fix_calls, ["POST"]),
        "/api/dev-boot": (p_dev_boot, ["GET", "POST"]),
        "/api/port-identity": (p_port_identity, ["POST"]),
        "/api/asset-extract": (p_asset_extract, ["POST"]),
        "/api/recompile": (port_recompile, ["GET", "POST"]),
        "/api/behaviour-check": (p_behaviour_check, ["POST"]),
        "/api/function-trace": (p_function_trace, ["GET", "POST"]),
        "/api/render-scan": (p_render_scan, ["GET", "POST"]),
        "/api/render-selftest": (p_render_selftest, ["GET", "POST"]),
        "/api/picture-check": (p_picture_check, ["POST"]),
        "/api/byte-order-check": (p_byte_order_check, ["GET", "POST"]),
        "/api/picture-check/options": (p_picture_options, ["GET", "POST"]),
        "/api/picture-check/image": (g_picture_image, ["GET"]),
        "/api/state-check": (p_state_check, ["POST"]),
        "/api/sound-check": (p_sound_check, ["POST"]),
        "/api/sound-check/clip": (g_sound_clip, ["GET"]),
        "/api/shiftability-check": (p_shiftability_check, ["POST"]),
        "/api/shiftability-check/image": (g_shiftability_image, ["GET"]),
        "/api/screenshot-sheet": (p_screenshot_sheet, ["POST"]),
        "/api/screenshot-sheet/image": (g_screenshot_sheet_image, ["GET"]),
        "/api/playthrough": (p_playthrough, ["GET", "POST", "DELETE"]),
        "/api/compilermap": (p_compilermap, ["GET", "POST"]),
        "/api/verification": (p_verification, ["POST"]),
    }
    for path, (fn, methods) in routes.items():
        mcp.custom_route(path, methods=methods)(with_project(fn))

    @mcp.custom_route("/api/playthrough/image", methods=["GET"])
    async def api_playthrough_image(request: Request) -> Response:
        if (bad := guard(request)):
            return bad
        from ...port import playthrough
        slug = request.query_params.get("slug") or ""
        name = request.query_params.get("file") or ""
        if not slug or not name:
            return Response(status_code=400)
        try:
            with net.progress.view():
                root = Path(net.project_row(slug)["root"])
            img = playthrough.image_path(root, name)
        except Exception:  # noqa: BLE001
            return Response(status_code=404)
        if img is None:
            return Response(status_code=404)
        return Response(img.read_bytes(), media_type="image/png", headers={"Cache-Control": "no-store"})

    from ..live_sections import Watcher
    watcher = Watcher(net, manager)
    streams = {'open': 0}

    @mcp.custom_route('/api/stream', methods=['GET'])
    async def api_stream(request: Request) -> Response:
        """Server-sent events for the open project's page: "changed" names the live feed's sections that moved
        (feed, claims, overview, sessions, map) with the newest event's id, and the page asks /api/live for only
        those. Checked by the same rules as every GUI read (guard: the window's secret in its user agent, or a
        signed-in browser session; EventSource sends both). Between checks the stream holds no worker thread, only
        an asyncio sleep; it ends when the page goes, the app shuts down, or after STREAM_SECONDS (the browser
        reconnects by itself)."""
        if (bad := guard(request)):
            return bad
        slug = request.query_params.get('slug', '')
        if streams['open'] >= STREAM_LIMIT:
            return JSONResponse({'error': 'Too many live streams are open; the page polls instead.'}, status_code=429)
        check = app.stream_call or call
        try:
            first = await check(watcher.signature, slug)
        except (NetworkError, ValueError) as e:
            return fail(e)

        async def events():
            streams['open'] += 1
            began = last_sent = time.monotonic()
            seen = first
            try:
                yield 'retry: 3000\n\n' + message('hello', {'sections': sorted(k for k in first if k != 'event'),
                                                            'event': first.get('event', 0)})
                while time.monotonic() - began < STREAM_SECONDS and not getattr(net, 'shutting_down', False):
                    await anyio.sleep(STREAM_CHECK_SECONDS)
                    if await request.is_disconnected():
                        return
                    try:
                        now = await check(watcher.signature, slug)
                    except (NetworkError, ValueError) as e:  # (the project was removed or renamed)
                        yield message('gone', {'error': str(e)})
                        return
                    except Exception:  # a busy database: the next check tries again
                        continue
                    moved = changed(seen, now)
                    if moved:
                        seen = now
                        last_sent = time.monotonic()
                        yield message('changed', {'sections': moved, 'event': now.get('event', 0)})
                    elif time.monotonic() - last_sent >= STREAM_PING_SECONDS:
                        last_sent = time.monotonic()
                        yield ': ping\n\n'  # (a comment: keeps proxies and the webview from closing an idle stream)
            finally:
                streams['open'] -= 1

        return StreamingResponse(events(), media_type='text/event-stream',
                                 headers={'Cache-Control': 'no-store', 'X-Accel-Buffering': 'no'})

    app.with_project = with_project
