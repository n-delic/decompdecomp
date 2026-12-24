"""The app as a whole: its state (versions, compilers, agents, settings), the project list, importing a
game, the function map (every function, sent only when it changed), the log and background jobs.
"""

from __future__ import annotations

import hashlib
import json
import platform
import shutil
import uuid
from pathlib import Path

import anyio
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from ... import __version__, consoles, hostenv, linuxvm, toolchains
from ...agents.api import API_PRESETS
from ...forks.project import SCOPES
from ...network import NetworkError
from .. import cleanup, edition, picker, saves, updates
from ..engine import COMPILERS, TOOLS
from ..support import MAX_DISC, job_error, static_file
from . import App

DEBUG_SUFFIXES = (".pdb", ".map", ".functions.jsonl")  # sidecars read by the PC and PS4 importers


def system_name() -> str:
    """The Linux distribution, as it names itself ("Ubuntu 24.04.1 LTS"), for bug reports: problems often depend on it
    (the window's WebKitGTK, the compilers' libraries)."""
    try:
        return platform.freedesktop_os_release().get("PRETTY_NAME", "")
    except OSError:
        return ""


def register(app: App) -> None:
    net, mcp, home, mcp_url, build_id = app.net, app.mcp, app.home, app.mcp_url, app.build_id
    manager, jobs, settings, guard, call, body = app.manager, app.jobs, app.settings, app.guard, app.call, app.body
    fail = app.fail

    def state() -> dict:
        own = {c.id: c for console in consoles.CONSOLES if hasattr(console, 'fixed_compilers')
               for c in console.kit_compilers()}
        tcs = [t for t in toolchains.status() if t["id"] in COMPILERS or t["id"] in TOOLS]
        for t in tcs:
            t["use"] = COMPILERS.get(t["id"]) or TOOLS[t["id"]]
            t["name"] = consoles.compiler_name(t["id"]) if t["id"] in COMPILERS else t["name"]
        return {"version": __version__, "build": build_id, "install": updates.installed(), "dev": edition.DEV,
                "platform": toolchains.current_platform(), "system": system_name(), "home": hostenv.shown_path(home.parent),
                "log_file": hostenv.shown_path(home / "logs" / "decomp.log"),
                "linux_vm": ({"ready": linuxvm.status()[0], "why": linuxvm.status()[1]} if linuxvm.wanted() else None),
                "toolchains": tcs,
                "compiler_choices": [{"id": cid, "name": compiler.name, "kind": "compiler",
                                      "license": "proprietary", "installed": True, "supported": True,
                                      "use": ""}  # (the name says which copy it is)
                                     for cid, compiler in own.items()],
                "agents": manager.detected(), "agents_detecting": manager.detecting(),
                "bridges_removed": [] if settings.data.get("bridges_removed_seen") else cleanup.report(home),
                "account_usage": manager.account_usage(), "api_presets": API_PRESETS, "settings": settings.public(), "mcp_url": mcp_url,
                # every console: names, status, compilers, layout, features (consoles/, Console.describe)
                "consoles": [c.describe() for c in consoles.CONSOLES]}

    def autopilot(slug: str) -> None:
        """Free matches first, in the background, when the user wants that (the default): a game started from
        scratch, on any platform, as soon as it's ready. A public decomp, or one not set up yet, says no."""
        if settings.data.get("autopilot", True):
            try:
                net.start_autopilot(slug)
            except NetworkError:
                pass

    def project_list() -> list[dict]:
        """The sidebar and the home page: every project with its progress and how many helper agents work on it
        right now. One that can't be read is still listed, with the reason: before, one odd project emptied the
        whole sidebar, or quietly went missing from it."""
        running: dict[str, int] = {}
        for s in manager.sessions.values():
            if s.state in ("starting", "working", "waiting"):
                running[s.slug] = running.get(s.slug, 0) + 1
        out = []
        for p in net.store.all("SELECT slug, name FROM projects ORDER BY id DESC"):
            try:
                out.append(net.summary(p["slug"]) | {"working": running.get(p["slug"], 0)})
            except Exception as e:  # noqa: BLE001
                jobs.logger.warning("project %s can't be read: %s", p["slug"], e, exc_info=not isinstance(e, NetworkError))
                progress_error = net.progress.errors.get(p["slug"])
                if progress_error:
                    out.append({"slug": p["slug"], "title": p["name"] or p["slug"], "working": 0,
                                "kind": "rom", "platform_short": "?", "functions": 0, "matched": 0,
                                "progress_error": progress_error})
                else:
                    out.append({"slug": p["slug"], "title": p["name"] or p["slug"], "working": 0,
                                "broken": job_error(e, jobs.log_path)})
        return out

    @mcp.custom_route("/api/projects", methods=["GET"])
    async def api_projects(request: Request) -> Response:
        """The project list. With `since` (the signature of the list the GUI has): {sig, projects}, or just
        {sig, same: true} when nothing changed, so the sidebar's ask every 5 s redraws nothing for hundreds of games.
        Without it, the list itself, as before."""
        if (bad := guard(request)):
            return bad
        projects = await call(project_list)
        if "since" not in request.query_params:
            return JSONResponse(projects)
        sig = hashlib.sha1(json.dumps(projects, sort_keys=True, default=str).encode()).hexdigest()[:16]
        if request.query_params["since"] == sig:
            return JSONResponse({"sig": sig, "same": True})
        return JSONResponse({"sig": sig, "projects": projects})

    @mcp.custom_route("/api/state", methods=["GET"])
    async def api_state(request: Request) -> Response:
        return guard(request) or JSONResponse(await call(state))

    @mcp.custom_route('/api/agent-prompts', methods=['GET', 'POST'])
    async def agent_prompts(request: Request) -> Response:
        from dataclasses import replace

        from .. import prompt_settings
        if (bad := guard(request, write=request.method == 'POST')):
            return bad
        try:
            data = await body(request) if request.method == 'POST' else request.query_params
            helper = manager.sessions.get(str(data.get('helper', ''))) if data.get('helper') else None
            if data.get('helper') and helper is None:
                raise NetworkError('This agent no longer exists. Refresh the agents list.')
            if request.method == 'POST':
                action = data.get('action', 'save')
                overrides = prompt_settings.validate(data.get('overrides', {}))
                if action not in {'save', 'preview'}:
                    raise ValueError('Choose save or preview.')
                if action == 'preview':
                    if helper:
                        draft = replace(helper, options={**helper.options, 'prompts': overrides}, prompt_config=None)
                        return JSONResponse({'initial': await call(manager.prompt, draft),
                                             'instructions': manager.app_instructions(draft)})
                    templates = prompt_settings.defaults() | overrides
                    return JSONResponse({'initial': '\n\n'.join(prompt_settings.LABELS[k] + '\n' + templates[k]
                                         for k in prompt_settings.FIELDS if k != 'instructions'),
                                         'instructions': templates['instructions']})
                if helper:
                    await call(manager.set_prompts, helper.id, overrides)
                else:
                    await call(prompt_settings.save_global, net, overrides)
            return JSONResponse(await call(prompt_settings.view, net, helper))
        except (NetworkError, ValueError, KeyError) as error:
            return fail(error)

    @mcp.custom_route('/api/agent-tools', methods=['GET', 'POST'])
    async def agent_tools(request: Request) -> Response:
        from .. import tool_policy, tools
        if (bad := guard(request, write=request.method == 'POST')):
            return bad
        try:
            await call(tool_policy.ensure, net)
            data = await body(request) if request.method == 'POST' else request.query_params
            helper = manager.sessions.get(str(data.get('helper', ''))) if data.get('helper') else None
            if data.get('helper') and helper is None:
                raise NetworkError('This agent no longer exists. Refresh the agents list.')
            if request.method == 'POST':
                if 'preset' in data:
                    names = tool_policy.preset_disabled(data['preset'])
                    if helper:
                        await call(manager.set_tools, helper.id, names)
                    else:
                        await call(tool_policy.set_preset, net, data['preset'])
                else:
                    name, enabled = data.get('name'), data.get('enabled')
                    tool_policy.validate([name])
                    if type(enabled) is not bool:
                        raise NetworkError('Tool enabled must be true or false.')
                    if helper:
                        await call(manager.set_tool, helper.id, name, enabled)
                    else:
                        await call(tool_policy.set_global, net, name, enabled)
            blocked = tool_policy.disabled(net)
            own = set(helper.options.get('disabled_tools', [])) if helper else set()
            usage = await call(tool_policy.usage, net)
            definitions = await mcp.list_tools()
            if helper:
                names = set(tools.project_tools(net, helper.slug, include_disabled=True))
                definitions = [t for t in definitions if t.name in names]
            entries = []
            for t in definitions:
                item = t.model_dump(mode='json', by_alias=True)
                name = t.name
                item.update(calls=usage.get(name, {}).get('calls', 0), required=name in tool_policy.REQUIRED,
                            global_disabled=name in blocked, enabled=name not in blocked | own,
                            schema_chars=len(json.dumps(item)))
                entries.append(item)
            return JSONResponse({'tools': entries, 'helper': helper.id if helper else None,
                                 'presets': [{'id': key, 'label': label,
                                              'tools': sum(t.name not in tool_policy.preset_disabled(key)
                                                           for t in definitions)}
                                             for key, (label, _) in tool_policy.PRESETS.items()],
                                 'coverage': 'Local counts begin when tool tracking starts. Earlier calls may not be recorded.'})
        except (NetworkError, ValueError, KeyError) as error:
            return fail(error)

    @mcp.custom_route("/api/manual-mcp", methods=["GET", "POST"])
    async def manual_mcp_connection(request: Request) -> Response:
        from .. import manual_mcp, prompt_settings, tools
        if (bad := guard(request, write=request.method == "POST")):
            return bad
        try:
            if request.method == "POST":
                data = await body(request)
                if data.get('action') == 'revoke':
                    await call(manual_mcp.revoke, net, settings, int(data['id']))
                    return JSONResponse({'ok': True})
                if data.get('action') != 'create':
                    raise ValueError('Choose create or revoke.')
                item = await call(manual_mcp.create, net, settings, str(data.get('slug') or ''))
                return JSONResponse({**item, 'url': mcp_url,
                                     'instructions': prompt_settings.effective(net, {})['instructions']})
            slug = request.query_params.get('slug')
            if slug:
                await call(net.project_row, slug)
            keep = set(tools.project_tools(net, slug)) if slug else set()
            definitions = await mcp.list_tools()
            return JSONResponse({'url': mcp_url, 'transport': 'Streamable HTTP',
                                 'connections': manual_mcp.connections(settings),
                                 'tools': [t.model_dump(mode='json', by_alias=True) for t in definitions if t.name in keep]})
        except (NetworkError, ValueError, KeyError) as e:
            return fail(e)

    @mcp.custom_route("/api/restore", methods=["POST"])
    async def api_restore(request: Request) -> Response:
        """A project rebuilt from a save (a folder, or a git repository's address) and the user's own copy of the
        game (app/saves.py), in the background."""
        if (bad := guard(request, write=True)):
            return bad
        data = await body(request)
        if not data.get("confirmed"):
            return fail(ValueError("confirm that this is your own legally obtained copy of the game"))
        source, game = str(data.get("source") or "").strip(), hostenv.local_path(str(data.get("path") or ""))
        if not source or not game.is_file():
            return fail(ValueError("pick the saved project (a folder or a git address) and your copy of the game"))
        return JSONResponse({"job": jobs.start("restore", lambda log: saves.restore(net, source, game, log=log))})

    @mcp.custom_route("/api/pick", methods=["POST"])
    async def api_pick(request: Request) -> Response:
        """A folder or file the user picks in the system's own chooser (picker.py): "" if they cancelled."""
        if (bad := guard(request, write=True)):
            return bad
        data = await body(request)
        try:
            return JSONResponse({"path": await call(picker.choose, str(data.get("kind") or ""), str(data.get("title") or ""))})
        except ValueError as e:
            return fail(e)

    @mcp.custom_route("/api/events", methods=["GET"])
    async def api_events(request: Request) -> Response:
        """The notification centre, for every project: `after=N` what happened since event N (no `after`: where the
        feed starts now), `recent=1` the latest, newest first, for its history panel."""
        if (bad := guard(request)):
            return bad
        q = request.query_params
        if q.get("recent"):
            cleared = int(settings.data.get("notes_cleared_to") or 0)
            return JSONResponse({"events": [e for e in await call(net.recent_events) if e["id"] > cleared]})
        after = q.get("after", "")
        return JSONResponse(await call(net.events_after, int(after) if after.isdigit() else None))

    def split_extras(game: Path, size: int, extras: str | None) -> None:
        """The files dropped with a game, sent after it in one upload (`extras`: [[name, bytes], ...]): a PC game's
        program database or linker map, or PS4 function map. Put them beside the uploaded program."""
        if not extras:
            return
        try:
            wanted = [(Path(str(name)).name, int(n)) for name, n in json.loads(extras)]
        except (ValueError, TypeError):
            raise ValueError("the files sent with the game aren't listed right") from None
        if any(not (name.lower().endswith(DEBUG_SUFFIXES) or name.lower() == "functions.jsonl")
               or name == game.name or n < 0 for name, n in wanted) or \
                sum(n for _, n in wanted) >= size:
            raise ValueError("only .pdb, .map or functions.jsonl sidecars can be sent with a game")
        with open(game, "r+b") as f:
            f.seek(size - sum(n for _, n in wanted))
            for name, n in wanted:
                (game.parent / name).write_bytes(f.read(n))
            f.truncate(size - sum(n for _, n in wanted))

    @mcp.custom_route("/api/import", methods=["POST"])
    async def api_import(request: Request) -> Response:
        """A game the user owns: the demo, an upload streamed to disk (discs are gigabytes), or a local path."""
        if (bad := guard(request, write=True)):
            return bad
        q = request.query_params
        toolchain = q.get("toolchain") or None
        scope = q.get("scope") or None  # what the project covers, where its console sets library code aside
        try:  # the answers to the console's import_options (JSON, an object of strings)
            options = json.loads(q.get("options") or "{}")
            if not isinstance(options, dict) or not all(isinstance(v, str) for v in options.values()):
                raise ValueError
        except ValueError:
            return fail(ValueError("options must be a JSON object of strings"))
        # every compiler of the game's console first (the proprietary ones with `accept`), so its test tries them all
        all_compilers, accept = q.get("all_compilers") == "1", q.get("accept") == "1"
        if scope not in (None, *SCOPES):
            return fail(ValueError(f"a project covers the game's own code or the whole program, not {scope!r}"))
        if q.get("demo") == "1":
            game: bytes | Path | None = static_file("demo/demo-quest-64.z64")
            if game is None:
                return fail(ValueError("the demo ROM is missing from this install"))
            name = "demo-quest-64.z64"
        else:
            if q.get("confirmed") != "1":
                return fail(ValueError("confirm that this is your own legally obtained copy of the game"))
            if q.get("path"):
                game = hostenv.local_path(q["path"])
                if not game.exists():  # (a folder too: a PC game's, whose own DLLs come along)
                    return fail(ValueError(f"no file or folder at {game}"))
                name = game.name
            else:
                name = Path(q.get("name") or "game.bin").name
                upload_dir = home / "uploads" / uuid.uuid4().hex[:8]  # keeps the file's own name
                upload_dir.mkdir(parents=True, exist_ok=True)
                game = upload_dir / name
                size = 0
                with open(game, "wb") as f:
                    async for chunk in request.stream():
                        size += len(chunk)
                        if size > MAX_DISC:
                            f.close()
                            game.unlink(missing_ok=True)
                            return fail(ValueError("that file is larger than any game disc"))
                        f.write(chunk)
                if size == 0:
                    game.unlink(missing_ok=True)
                    return fail(ValueError("the file was empty"))
                try:
                    split_extras(game, size, q.get("extras"))
                except ValueError as e:
                    shutil.rmtree(game.parent, ignore_errors=True)
                    return fail(e)
        uploaded = isinstance(game, Path) and game.parent.parent == home / "uploads"

        def work(log):
            try:
                slug = net.import_rom(game, toolchain=toolchain, confirmed=True, name=name, log=log, scope=scope,
                                     options=options)
            finally:
                if uploaded:
                    shutil.rmtree(game.parent, ignore_errors=True)
            if all_compilers:
                net.install_compilers(slug, accept, retest=toolchain is None, log=log)
            settings.data["last_project"] = slug
            settings.save()
            autopilot(slug)
            return {"slug": slug}
        return JSONResponse({"job": jobs.start("import", work)})

    COLUMN_KEYS = ("vram", "cc", "ccx")
    GZIP_FROM_BYTES = 4096  # smaller answers aren't worth compressing

    def packed(request: Request, data: dict) -> Response:
        raw = json.dumps(data, separators=(",", ":")).encode()
        if len(raw) > GZIP_FROM_BYTES and "gzip" in request.headers.get("accept-encoding", ""):
            import gzip
            return Response(gzip.compress(raw, 1), media_type="application/json",
                            headers={"Content-Encoding": "gzip", "Vary": "Accept-Encoding"})
        return Response(raw, media_type="application/json")

    _map_cache: dict[str, tuple[str, bytes, bytes | None]] = {}
    _map_lock = anyio.Lock()

    def invalidate_map(slug: str) -> None:
        _map_cache.pop(slug, None)

    app.invalidate_map = invalidate_map

    def map_response(request: Request, raw: bytes, gz: bytes | None) -> Response:
        if gz is not None and "gzip" in request.headers.get("accept-encoding", ""):
            return Response(gz, media_type="application/json",
                            headers={"Content-Encoding": "gzip", "Vary": "Accept-Encoding"})
        return Response(raw, media_type="application/json", headers={"Vary": "Accept-Encoding"})

    @mcp.custom_route("/api/map", methods=["GET"])
    async def api_map(request: Request) -> Response:
        """Every function, for the map and the table. `since`: the signature the GUI has; when nothing changed, the
        answer is just that (a big game's map is megabytes, and the GUI asks every few seconds). Rows go as arrays
        under `keys`, gzipped when the browser takes it. A request without `since` is a forced refresh: renames,
        splits and live-feed gaps aren't in the signature, so its full answer must never come from the cache."""
        if (bad := guard(request)):
            return bad
        slug = request.query_params.get("slug", "")
        since = request.query_params.get("since")

        try:
            sig = await call(net.map_signature, slug)
        except (NetworkError, ValueError) as e:
            return fail(e)

        if since == sig:
            return Response(b'{"sig":"' + sig.encode() + b'","same":true}', media_type="application/json")

        entry = _map_cache.get(slug)
        if since is not None and entry is not None and entry[0] == sig:
            return map_response(request, entry[1], entry[2])

        async with _map_lock:
            # A request may have waited behind another build while helpers changed the project.
            try:
                sig = await call(net.map_signature, slug)
            except (NetworkError, ValueError) as e:
                return fail(e)
            if since == sig:
                return JSONResponse({"sig": sig, "same": True})
            entry = _map_cache.get(slug)
            if since is not None and entry is not None and entry[0] == sig:
                return map_response(request, entry[1], entry[2])

            def build() -> tuple[bytes, bytes | None]:
                rows = net.function_map(slug)
                keys = list(rows[0]) if rows else []  # every field function_map gives: a list of them here lost polished and not_c
                data = {"sig": sig, "keys": keys, "rows": [[r[k] for k in keys] for r in rows]}
                raw = json.dumps(data, separators=(",", ":")).encode()
                gz = None
                if len(raw) > GZIP_FROM_BYTES:
                    import gzip
                    gz = gzip.compress(raw, 1)
                return raw, gz

            try:
                raw_bytes, gz_bytes = await call(build)
                _map_cache[slug] = (sig, raw_bytes, gz_bytes)
            except (NetworkError, ValueError) as e:
                return fail(e)

        return map_response(request, raw_bytes, gz_bytes)

    @mcp.custom_route("/api/mapcolumns", methods=["GET"])
    async def api_map_columns(request: Request) -> Response:
        """The compiler map's colours for the ROM map (MIPS games), asked for after the map is drawn."""
        if (bad := guard(request)):
            return bad
        try:
            rows = await call(net.map_columns, request.query_params.get("slug", ""))
        except (NetworkError, ValueError) as e:
            return fail(e)
        return packed(request, {"keys": COLUMN_KEYS, "rows": rows})

    @mcp.custom_route("/api/log", methods=["GET"])
    async def api_log(request: Request) -> Response:
        """The end of decompdecomp's log, to read in the app or attach to a bug report."""
        if (bad := guard(request)):
            return bad
        path = home / "logs" / "decomp.log"
        try:
            with open(path, "rb") as f:
                f.seek(max(0, path.stat().st_size - (512 << 10)))
                text = f.read().decode("utf-8", "replace")
        except OSError:
            text = "(nothing logged yet)"
        return Response(text, media_type="text/plain; charset=utf-8",
                        headers={"Content-Disposition": 'inline; filename="decomp.log"'})

    @mcp.custom_route("/api/job", methods=["GET"])
    async def api_job(request: Request) -> Response:
        if (bad := guard(request)):
            return bad
        job = jobs.jobs.get(request.query_params.get("id", ""))
        return JSONResponse(job) if job else fail(ValueError("no such job"), 404)

    @mcp.custom_route("/api/job/cancel", methods=["POST"])
    async def api_cancel_job(request: Request) -> Response:
        if (bad := guard(request, write=True)):
            return bad
        data = await body(request)
        return JSONResponse({"cancelled": jobs.cancel(str(data.get("id") or ""))})

    app.autopilot = autopilot
