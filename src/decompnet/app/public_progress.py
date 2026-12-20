"""A project's matched functions on the owner's public progress page, for the projects they chose.

The page is a Cloudflare Worker (decompile.wtf, or your own). You sign in to it with GitHub (the device flow: a code
entered on github.com; no access to your repositories is asked for), and nothing is sent until a project is published.
An account the page's owner hasn't verified may send a few functions a day; the rest go up on later days. Only matched functions go: name and size (no name for "numbers only"), never
assembly or unmatched functions. A function links to its file when the project's GitHub repository is public and the
file is pushed; a project with no repository sends the C; a private one, or one hosted elsewhere, sends neither.

After the first time only what changed is sent. What the page already has is kept here, a digest per function."""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import threading
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from urllib.parse import quote, urlencode

from .. import consoles, toolchains
from ..forks.project import _file_sha1
from ..hostenv import NO_WINDOW
from ..https import ssl_context
from ..network import IN_BUILD, SET_ASIDE, NetworkError
from . import saves

ADDRESS = "https://decompile.wtf"
DEVICE_PAGE = "https://github.com/login/device"
BATCH = 40  # functions a request: the Worker's limit
BATCH_BYTES = 700_000
CODE_BYTES = 100_000
EVERY_SECONDS = 900  # published projects in use are brought up to date this often
_GITHUB = re.compile(r"(?:https://github\.com/|git@github\.com:|ssh://git@github\.com/)([\w.-]+)/([\w.-]+?)(?:\.git)?/?$")
_lock = threading.Lock()  # the settings file


# ---------------------------------------------------------------- settings

def _read(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.touch(mode=0o600)
    temporary.write_text(json.dumps(data), encoding="utf-8")
    temporary.replace(path)


def settings(home: Path) -> dict:
    data = _read(Path(home) / "public-progress.json")
    # Always decompile.wtf; DECOMP_PUBLIC_PROGRESS_URL points a test copy of the app at a test page. A session is one
    # page's, so it's dropped when the page changes.
    page = (os.environ.get("DECOMP_PUBLIC_PROGRESS_URL") or ADDRESS).rstrip("/")
    if data.get("url") and data["url"] != page:
        data["session"] = data["login"] = ""
    data["url"] = page
    data.setdefault("session", "")
    data.setdefault("login", "")
    data.setdefault("projects", {})
    return data


def status(home: Path, slug: str) -> dict:
    """What the project's card shows. Never the token."""
    data = settings(home)
    project = data["projects"].get(slug, {})
    return {"url": data["url"], "login": data["login"] if data["session"] else "", "published": bool(project.get("published")),
            "names": project.get("names", True), "page": f"{data['url']}/g/{project['id']}" if project.get("id") else "",
            "last": project.get("last", "")}


def configure(home: Path, slug: str, *, published: bool | None = None, names: bool | None = None) -> None:
    with _lock:
        data = settings(home)
        project = data["projects"].setdefault(slug, {"id": uuid.uuid4().hex})
        if published is not None:
            project["published"] = bool(published)
        if names is not None:
            project["names"] = bool(names)
        _write(Path(home) / "public-progress.json", data)


# ---------------------------------------------------------------- the project's repository

def _git(folder: Path, *args: str) -> str | None:
    try:
        done = subprocess.run(["git", "-C", str(folder), "-c", "core.quotepath=false", *args], capture_output=True,
                              text=True, encoding="utf-8", errors="replace", timeout=60, creationflags=NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return done.stdout if done.returncode == 0 else None


def _is_public(url: str) -> bool:
    """Whether a visitor without an account can open it. A failure to ask stops the upload rather than guessing."""
    request = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "decompdecomp"})
    try:
        with urllib.request.urlopen(request, timeout=20, context=ssl_context()):
            return True
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return False
        raise NetworkError(f"GitHub answered {error.code} when asked whether the repository is public. Try later.") from error
    except OSError as error:
        raise NetworkError(f"Could not ask GitHub whether the repository is public: {error}") from error


def repository(folders: list[Path], is_public=_is_public) -> dict:
    """{"kind": "none" | "public" | "private"}; a public one also has its address and `link(path)`'s table: each
    pushed file, unchanged here, under its path from the repository's root and the folder that was asked."""
    private = False
    for folder in folders:
        top = _git(folder, "rev-parse", "--show-toplevel") if folder.is_dir() else None
        if top is None:
            continue
        root = Path(top.strip())
        upstream = (_git(root, "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{upstream}") or "").strip()
        remote, _, branch = upstream.partition("/")
        remotes = (_git(root, "remote") or "").split()
        if not remotes:
            continue
        remote = remote if remote in remotes else "origin" if "origin" in remotes else remotes[0]
        found = _GITHUB.match((_git(root, "remote", "get-url", remote) or "").strip())
        if not found:
            private = True  # hosted somewhere we can't check: treated as the owner's alone
            continue
        address = f"https://github.com/{found[1]}/{found[2]}"
        if not is_public(address):
            private = True
            continue
        files = {}
        ref, at = upstream, branch
        if not branch:
            # A fork works on its own branch (decomp-wtf), with no upstream: its files link to the commit it left the
            # GitHub repository's default branch at, which GitHub has. Without this no fork's function had a link.
            default = (_git(root, "rev-parse", "--abbrev-ref", f"{remote}/HEAD") or "").strip()
            candidates = [default] if default and default != f"{remote}/HEAD" else [f"{remote}/main", f"{remote}/master"]
            for candidate in candidates:
                base = (_git(root, "merge-base", "HEAD", candidate) or "").strip()
                if base:
                    ref, at = base, base
                    break
        if at:
            tracked = set((_git(root, "ls-tree", "-r", "--name-only", ref) or "").splitlines())
            changed = set((_git(root, "diff", "--name-only", ref) or "").splitlines())
            prefix = (_git(folder, "rev-parse", "--show-prefix") or "").strip()
            for path in tracked - changed:
                link = f"{address}/blob/{quote(at)}/{quote(path)}"
                files[path] = link
                if prefix and path.startswith(prefix):
                    files.setdefault(path[len(prefix):], link)
        return {"kind": "public", "url": address, "files": files}
    return {"kind": "private" if private else "none"}


def _folders(net, proj, cfg: dict) -> list[Path]:
    chosen = [cfg.get("auto_commit_folder"), cfg.get("repository_sync_folder")]
    chosen.append(saves.save_folder(net, proj["slug"]) if net.is_rom(proj) else proj["root"])
    return [Path(f).expanduser() for f in chosen if f]


# ---------------------------------------------------------------- what to send

def about(net, slug: str) -> dict:
    """The project header's chips, as the app draws them: console, game ID, region, default compiler and its flags."""
    try:
        ov = net.overview(slug, quick=True)
    except Exception:  # the chips never stand between the user and publishing
        return {}
    rom, fork = ov.get("rom") or {}, ov.get("kind") == "fork"
    compiler = ov.get("compiler") or {}
    out = {"console": ov.get("platform_name") or "", "code": rom.get("game_code") or "",
           "region": "" if fork else rom.get("region") or "",
           "compiler": (ov.get("compiler_label") if fork else compiler.get("name")) or "",
           "flags": "" if fork else " ".join(compiler.get("flags") or [])}
    chips = {k: str(v)[:120] for k, v in out.items() if v}
    if fork and ov.get("origin") != "scratch":
        chips["public"] = True  # a fork of a public decomp: the sidebar's branch icon
    return chips


def _count_globals(net, proj) -> int:
    from .globals_view import _GLOBALS_WHERE

    if getattr(net, "fork_slug", None) and net.fork_slug(proj["slug"]):
        return 0  # globals_list lists none for a project-mode game
    try:
        return int(net.project_store(proj["id"]).one(f"SELECT COUNT(*) AS n {_GLOBALS_WHERE}", proj["id"])["n"])
    except Exception:  # a project with no globals table: the tab shows none
        return 0


def collect(net, slug: str, names: bool, repo: dict) -> tuple[dict, dict[str, dict]]:
    """The game's totals and its matched functions by key."""
    proj = net._project(slug)
    cfg = net.cfg(proj)
    store = net.project_store(proj["id"])
    totals = store.one(f"SELECT COUNT(*) AS n, COALESCE(SUM(size), 0) AS bytes FROM functions "
                       f"WHERE project_id=? AND NOT {SET_ASIDE}", proj["id"])
    rows = store.all(f"SELECT name, unit, size, meta FROM functions WHERE project_id=? AND status='matched' "
                     f"AND NOT {SET_ASIDE}", proj["id"])
    code: dict[str, str] = {}
    if repo["kind"] == "none" and names:
        wanted = [r["name"] for r in rows]
        for start in range(0, len(wanted), 400):
            for r in saves._function_rows(net, proj["id"], sources=True, names=wanted[start:start + 400]):
                if r["status"] == "matched" and r["matched_source"]:
                    code[f"{r['unit'] or ''}\0{r['name']}"] = r["matched_source"]
    functions = {}
    for r in rows:
        identity = f"{r['unit'] or ''}\0{r['name']}"
        entry = {"key": hashlib.sha256(identity.encode()).hexdigest()[:24], "name": r["name"] if names else "",
                 "size": r["size"] or 0, "link": "", "code": ""}
        if names and repo["kind"] == "public":
            own = json.loads(r["meta"] or "{}").get("source")  # a project-mode function's file in its repository
            path = own if own and not net.is_rom(proj) else "src/" + saves._source_file(r["name"])
            entry["link"] = repo["files"].get(str(path).replace("\\", "/"), "")
        source = code.get(identity, "")
        if len(source.encode()) <= CODE_BYTES:
            entry["code"] = source
        functions[entry["key"]] = entry
    chips = about(net, slug)
    if names:
        chips["globals"] = _count_globals(net, proj)
    game = {"about": chips, "title": str(proj["name"])[:200], "platform": str(cfg.get("platform") or "")[:40],
            "repo": repo.get("url", ""), "functions": totals["n"], "bytes": totals["bytes"]}
    return game, functions


MAP_ROWS = 40_000     # functions, and globals, that the page's maps hold
PART_CHARS = 400_000  # of their JSON in one request


def function_rows(net, slug: str, published: set[str], names: bool) -> dict:
    """The app's function map, in its order (address, then file): for each function its state (matched `m`, polished
    `p`, SDK code `s`, otherwise set aside `a` or to do `.`), address, instruction count, name and, where the compiler
    map has a guess, which compiler it looks like. Only a match the page has is drawn as one, with its page key (its C
    or link); nothing says how close an unfinished one is."""
    proj = net._project(slug)
    compilers: list[str] = []
    looks: dict[int, tuple[int, int]] = {}
    if hasattr(net, "map_columns") and not (getattr(net, "fork_slug", None) and net.fork_slug(slug)):
        for address, kind, odd in net.map_columns(slug):
            if kind not in compilers:
                compilers.append(kind)
            looks[address] = (compilers.index(kind), int(odd))
    rows = []
    for r in net.project_store(proj["id"]).all(
            f"SELECT name, unit, vram, n_insns, status, readable, meta FROM functions WHERE project_id=? "
            f"AND {IN_BUILD} ORDER BY vram, unit, id LIMIT ?", proj["id"], MAP_ROWS):
        identity = f"{r['unit'] or ''}\0{r['name']}"
        key = hashlib.sha256(identity.encode()).hexdigest()[:24]
        state, name = ".", (r["name"] if names else "")
        if r["status"] == "matched" and key in published:
            state = "p" if r["readable"] else "m"
        elif r["status"] == "asm":
            proof = json.loads(r["meta"] or "{}").get("verified_assembly")
            state = "s" if isinstance(proof, dict) and proof.get("kind") == "sdk" else "a"
        compiler, odd = looks.get(r["vram"], (-1, 0))
        rows.append([state, r["vram"], r["n_insns"], name, compiler, odd, key if state in "mp" else ""])
    return {"compilers": compilers, "rows": rows}


def global_rows(net, slug: str, names: bool) -> dict:
    """The Globals tab's columns: name, address, type, size, kind and description; never its value."""
    from .globals_view import globals_list

    if not names:
        return {"reason": "This project publishes totals only.", "rows": []}
    listed = globals_list(net, slug)
    at = {key: i for i, key in enumerate(listed["keys"])}
    aside = {address for address, _ in listed.get("aside", [])}
    return {"reason": listed.get("reason", ""), "rows": [
        [r[at["address"]], r[at["name"]], r[at["original"]], r[at["type"]], r[at["size"]], r[at["kind"]],
         int(r[at["polished"]]), int(r[at["address"]] in aside), r[at["description"]]]
        for r in listed["rows"][:MAP_ROWS]]}


def details(net, slug: str, published: set[str], names: bool, others: list[str] = ()) -> dict[str, str]:
    rows = function_rows(net, slug, published, names)
    for other in others:  # another project of the same ROM: its matches fill the addresses this one hasn't matched
        try:
            theirs = {r[1]: r for r in function_rows(net, other, published, names)["rows"] if r[0] in "mp"}
        except (NetworkError, OSError, ValueError):
            continue
        for row in rows["rows"]:
            if row[0] not in "mp" and row[1] in theirs:
                row[0], row[6] = theirs[row[1]][0], theirs[row[1]][6]
    return {kind: json.dumps(data, separators=(",", ":")) for kind, data in
            (("functions", rows), ("globals", global_rows(net, slug, names)), ("rom", rom_rows(net, slug, names)),
             ("work", work_rows(net, slug, names)))}


WORK_VERSION = 1


def work_rows(net, slug: str, names: bool) -> dict:
    """What a contributor's decomp-match (the gateway's `match`) needs to help with this game from their own ROM:
    each open function's key, name, file, address, ROM offset, size, compiler and relocations, and every symbol's
    [address, size] to link their candidate. Never its bytes or assembly: those come from their ROM. Only ROM projects with
    names published take contributions; the rest send an empty list."""
    from ..project import compiler_for

    proj = net._project(slug)
    if not names or not getattr(net, "is_rom", lambda p: False)(proj):
        return {"version": WORK_VERSION, "rows": []}
    cfg = net.cfg(proj)
    store = net.project_store(proj["id"])
    compilers: list[dict] = []
    rows, symbols = [], {}
    for r in store.all(f"SELECT name, unit, vram, rom_offset, size, relocs, status, meta, best_score FROM functions WHERE project_id=? "
                       f"AND {IN_BUILD} ORDER BY vram, unit, id LIMIT ?", proj["id"], MAP_ROWS):
        if r["vram"] is not None:
            symbols.setdefault(r["name"], [r["vram"], r["size"] or 0])
        if r["status"] in ("matched", "asm") or r["rom_offset"] is None or not r["size"]:
            continue
        profile = compiler_for(cfg, r["vram"], r)
        compiler = {"toolchain": profile.get("toolchain"), "flags": list(profile.get("flags") or [])}
        if compiler not in compilers:
            compilers.append(compiler)
        try:
            relocs = json.loads(r["relocs"] or "[]")
        except ValueError:
            relocs = []
        key = hashlib.sha256(f"{r['unit'] or ''}\0{r['name']}".encode()).hexdigest()[:24]
        # (the best score so far: the page hands a newcomer one that's nearly there first)
        best = r["best_score"] if isinstance(r["best_score"], int | float) else None
        rows.append([key, r["name"], r["unit"] or "", r["vram"], r["rom_offset"], r["size"], compilers.index(compiler), relocs,
                     best])
    for g in global_rows(net, slug, names)["rows"]:
        if isinstance(g[0], int) and g[1]:
            symbols.setdefault(g[1], [g[0], g[4] if isinstance(g[4], int) else 0])
    return {"version": WORK_VERSION, "platform": cfg.get("platform") or "", "arch": proj["arch"] or "",
            "big_endian": bool(proj["big_endian"]), "compilers": compilers, "symbols": symbols, "rows": rows}


def review(net, home: Path, log, *, get=None, post=None) -> dict:
    """Judge what contributors sent through decomp-match: each pending C is compiled here with this game's own
    compiler and linker, like any helper's attempt, so only exact bytes count. A match is recorded here as theirs
    and goes up with the next publish; every verdict goes back to the page, which tells them."""
    data = settings(home)
    if not data["session"]:
        raise NetworkError("Sign in to the progress page first.")
    get = get or (lambda url: _ask(urllib.request.Request(url, headers={
        "User-Agent": "decompdecomp", "Authorization": f"Bearer {data['session']}"}), "the progress page"))
    post = post or _post
    by_game: dict[str, str] = {}
    for slug, project in data["projects"].items():
        if project.get("id"):
            by_game.setdefault(project["id"], slug)
    games = (get(f"{data['url']}/api/review/games") or {}).get("games") or []
    check = getattr(log, "check_cancel", None)
    judged = matched = 0
    for row in games:
        slug = by_game.get(row.get("game"))
        if not slug:
            log(f"{row.get('n')} submissions wait for a game this computer doesn't publish ({str(row.get('game'))[:12]}…).")
            continue
        pending = (get(f"{data['url']}/api/review/pending?game={row['game']}&limit=200") or {}).get("pending") or []
        log(f"{slug}: {len(pending)} submissions to judge.")
        here = 0
        for item in pending:
            if check:
                check()
            agent = net.attribution_agent(f"decompile.wtf:{item.get('login') or 'contributor'}")
            score, detail = None, ""
            try:
                result = net.attempt(agent, item["name"], item["source"], slug)
                score = 0 if result.get("matched") else result.get("score")
                detail = "byte-identical" if score == 0 else str(result.get("text") or "")[-1500:]
            except (NetworkError, toolchains.ToolchainError) as error:
                detail = str(error)[:1500]
            finally:
                store = net.project_store(net._project(slug)["id"])
                with store.tx() as db:
                    db.execute("DELETE FROM claims WHERE agent_id=?", (agent.id,))
            post(data["url"] + "/api/review/verdict", data["session"],
                 {"id": item["id"], "score": score, "detail": detail})
            judged += 1
            matched += score == 0
            here += score == 0
            log(f"{item['name']} from {item.get('login')}: {'matches' if score == 0 else f'score {score}'}")
        if here:
            publish(net, home, slug, log)
    log(f"Judged {judged} submissions: {matched} match.")
    return {"judged": judged, "matched": matched}


def rom_rows(net, slug: str, names: bool) -> dict:
    """The ROM Map, as the app's overview draws it from the ROM Explorer's saved scan: each region (an asset group
    as one, like the app) with its start, end, type and label, in ROM order. Never the ROM's bytes; with names off,
    no labels. Nothing for a project with no saved scan."""
    from . import view_cache

    try:
        report = view_cache.load(net, net._project(slug), "rom-explorer") or {}
    except Exception:  # (the map never stands between the user and publishing)
        return {"rows": []}
    if not report.get("available"):
        return {"rows": []}
    regions = [r for r in report.get("regions") or [] if isinstance(r, dict)]
    by_id, grouped, rows = {r.get("id"): r for r in regions}, set(), []

    def label(r) -> str:
        if not names:
            return ""
        annotation, symbols = r.get("annotation") or {}, r.get("symbols") or []
        asset = r.get("detected_asset") or {}
        found = annotation.get("name") or (r.get("functions") or [None])[0] or \
            (symbols[0].get("name") if symbols and isinstance(symbols[0], dict) else None) or asset.get("resource_path")
        return str(found or "")[:120]

    for group in report.get("asset_groups") or []:
        ids = [i for i in group.get("region_ids") or [] if i in by_id]
        if not ids:
            continue
        grouped.update(ids)
        kinds = {(by_id[i].get("annotation") or {}).get("kind") or by_id[i].get("kind") for i in ids}
        rows.append([group.get("start", by_id[ids[0]].get("start")), group.get("end", by_id[ids[-1]].get("end")),
                     kinds.pop() if len(kinds) == 1 else "data", str(group.get("label") or "")[:120] if names else "", 1])
    for r in regions:
        if r.get("id") not in grouped:
            rows.append([r.get("start"), r.get("end"), (r.get("annotation") or {}).get("kind") or r.get("kind") or "other",
                         label(r), 0])
    rows = [r for r in rows if isinstance(r[0], int) and isinstance(r[1], int)]
    rows.sort(key=lambda r: r[0])
    return {"rows": rows[:MAP_ROWS], "size": report.get("size")}


def _matched_at(net, slug: str) -> dict[str, object]:
    """A project's published-match keys and where each is: its address, else (no address) its name."""
    proj = net._project(slug)
    return {hashlib.sha256(f"{r['unit'] or ''}\0{r['name']}".encode()).hexdigest()[:24]:
            r["vram"] if r["vram"] is not None else r["name"]
            for r in net.project_store(proj["id"]).all(
                f"SELECT name, unit, vram FROM functions WHERE project_id=? AND status='matched' AND NOT {SET_ASIDE}",
                proj["id"])}


def _remember_rom(home: Path, slug: str, sha1: str) -> tuple[dict, dict]:
    with _lock:
        data = settings(home)
        project = data["projects"].setdefault(slug, {"id": uuid.uuid4().hex})
        if sha1 and project.get("rom") != sha1:
            project["rom"] = sha1
            _write(Path(home) / "public-progress.json", data)
    return data, project


def _retire(home: Path, data: dict, slug: str, project: dict, post, log) -> None:
    """A project merged into another's page: its own page, if it had one, comes down."""
    old = Path(home) / "public-progress" / f"{project['id']}.json"
    if old.exists():
        post(data["url"] + "/api/remove", data["session"], {"id": project["id"]})
        old.unlink(missing_ok=True)
        log("  Its own page was taken down: it is part of the other project's page now.")


# ---------------------------------------------------------------- the matches, for others to start from

BUNDLE_RAW = 150_000  # characters of a part's JSON before compression (about 30 KB compressed)
BUNDLE_VERSION = 1


def bundle(net, slug: str, published: set[str]) -> tuple[dict[str, str], dict]:
    """A ROM project's published matches and its best attempts at the rest, for anyone who imports the same ROM:
    each function's C, name, address and file (an attempt with its score), and the files' headers (the C needs
    their types). Matches and attempts go in parts of their own, split by source file and named by their content,
    so a new match or a better attempt changes one part and the page stores and serves each part once. Attempts
    are only in the bundle, never shown on the page as work done. Returns {digest: compressed part} and the
    manifest that lists them."""
    import base64
    import gzip

    proj = net._project(slug)
    store = net.project_store(proj["id"])
    names = [r["name"] for r in store.all(
        f"SELECT name, unit FROM functions WHERE project_id=? AND status='matched' AND NOT {SET_ASIDE}", proj["id"])
        if hashlib.sha256(f"{r['unit'] or ''}\0{r['name']}".encode()).hexdigest()[:24] in published]
    tried = [r["name"] for r in store.all(
        f"SELECT name FROM functions WHERE project_id=? AND status='open' AND best_score IS NOT NULL "
        f"AND NOT {SET_ASIDE}", proj["id"])]
    files: dict[str, dict[str, list]] = {"functions": {}, "attempts": {}}
    units: set[str] = {""}
    wanted = names + tried
    for start in range(0, len(wanted), 400):
        for r in saves._function_rows(net, proj["id"], sources=True, names=wanted[start:start + 400]):
            unit = r["unit"] or ""
            if r["status"] == "matched" and r.get("matched_source") and len(r["matched_source"]) <= CODE_BYTES:
                entry, kind = {"name": r["name"], "vram": r["vram"], "unit": unit, "code": r["matched_source"]}, "functions"
            elif r["status"] == "open" and r.get("best_source") and r.get("best_score") is not None \
                    and len(r["best_source"]) <= CODE_BYTES:
                entry, kind = {"name": r["name"], "vram": r["vram"], "unit": unit, "code": r["best_source"],
                               "score": r["best_score"]}, "attempts"
            else:
                continue
            units.add(unit)
            files[kind].setdefault(unit or saves._source_file(r["name"]), []).append(entry)
    headers = {}
    for unit in sorted(units):
        context = net._context(proj["id"], unit)
        if context is not None and context["header"]:
            headers[unit] = context["header"]
    groups: list[dict] = []
    for kind, by_file in (*files.items(), ("headers", {u: [h] for u, h in headers.items()})):
        total = sum(len(json.dumps(v)) for v in by_file.values())
        buckets = 1
        while total / buckets > BUNDLE_RAW:
            buckets *= 2  # (a power of two: a part's files stay together until its kind doubles)
        mine = [{"functions": [], "attempts": [], "headers": {}} for _ in range(buckets)]
        for file in sorted(by_file):
            group = mine[int(hashlib.sha256(f"{kind}\0{file}".encode()).hexdigest(), 16) % buckets]
            if kind == "headers":
                group["headers"][file] = by_file[file][0]
            else:
                group[kind].extend(by_file[file])
        groups += mine
    parts = {}
    for group in groups:
        group = {k: v for k, v in group.items() if v}
        if not group:
            continue
        raw = json.dumps(group, sort_keys=True, separators=(",", ":")).encode()
        packed = base64.b64encode(gzip.compress(raw, mtime=0)).decode()
        parts[hashlib.sha256(raw).hexdigest()[:32]] = packed
    manifest = {"version": BUNDLE_VERSION, "parts": sorted(parts), "functions": len(names),
                "attempts": sum(len(v) for v in files["attempts"].values())}
    return parts, manifest


def send_bundle(net, slug: str, data: dict, game: dict, published: set[str], kept: dict, post, save) -> None:
    """Send the parts the page doesn't have, then the list of them (the page drops parts no longer listed)."""
    parts, manifest = bundle(net, slug, published)
    on_page = set(kept.get("bundle_parts") or [])
    waiting, size = [], 0
    for digest in sorted(parts):
        if digest in on_page:
            continue
        if waiting and size + len(parts[digest]) > PART_CHARS:
            post(data["url"] + "/api/sync", data["session"], {"game": game, "parts": waiting})
            on_page.update(p["digest"] for p in waiting)
            kept["bundle_parts"] = sorted(on_page)
            save()
            waiting, size = [], 0
        waiting.append({"digest": digest, "data": parts[digest]})
        size += len(parts[digest])
    text = json.dumps(manifest, separators=(",", ":"))
    digest = hashlib.sha256(text.encode()).hexdigest()[:16]
    if not waiting and kept.get("bundle") == digest:
        return
    post(data["url"] + "/api/sync", data["session"], {
        "game": game, "parts": waiting, "keep": manifest["parts"],
        "blob": {"kind": "bundle", "part": 0, "parts": 1, "data": text}})
    kept["bundle_parts"], kept["bundle"] = manifest["parts"], digest
    save()


def _get(url: str) -> dict | None:
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "decompdecomp"}),
                                    timeout=60, context=ssl_context()) as response:
            return json.loads(response.read() or b"null")
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return None
        raise NetworkError(f"The progress page refused: {error.code}.") from error
    except (OSError, ValueError) as error:
        raise NetworkError(f"Could not reach the progress page: {error}") from error


def download(url: str, sha1: str, *, get=_get) -> dict | None:
    """The matches the page has for a game, by its ROM's SHA-1: {"functions": [...], "headers": {...}}, or None."""
    import base64
    import gzip

    manifest = get(f"{url}/g/{sha1}/bundle")
    if not isinstance(manifest, dict) or manifest.get("version") != BUNDLE_VERSION:
        return None
    out = {"functions": [], "attempts": [], "headers": {}}
    for digest in manifest.get("parts") or []:
        if not re.fullmatch(r"[0-9a-f]{32}", str(digest)):
            continue
        part = get(f"{url}/g/{sha1}/bundle/{digest}")
        try:
            raw = gzip.decompress(base64.b64decode((part or {}).get("data", "")), )
        except (ValueError, OSError):
            continue
        if hashlib.sha256(raw).hexdigest()[:32] != digest:  # not what was listed: not used
            continue
        group = json.loads(raw)
        out["functions"].extend(f for f in group.get("functions") or [] if isinstance(f, dict))
        out["attempts"].extend(f for f in group.get("attempts") or [] if isinstance(f, dict)
                               and isinstance(f.get("score"), int) and f["score"] > 0)
        out["headers"].update({k: v for k, v in (group.get("headers") or {}).items() if isinstance(v, str)})
    return out


def linked_matches(url: str, sha1: str, *, get=_get) -> str:
    """What to tell someone whose game's page has no bundle. A page published from a project with a public
    repository (a fork of a community decomp) lists its matches as links into that repository, not C: there is
    nothing to import, and its names, headers and addresses aren't this project's, so the way to use them is to
    continue that decomp. Before this the app told the ROM project of an N64 game that nobody had published
    matches, while its page, published from a fork, showed 2,000."""
    nothing = "No one has published matches for this game yet."
    try:
        rows = (get(f"{url}/g/{sha1}/data/functions") or {}).get("rows") or []
        keys = [r[6] for r in rows if isinstance(r, list) and len(r) > 6 and r[0] in ("m", "p") and r[6]]
        if not keys:
            return nothing
        first = get(f"{url}/g/{sha1}/code/{keys[0]}") or {}
    except (NetworkError, AttributeError, TypeError):
        return nothing
    repo = first.get("repo") if isinstance(first, dict) else ""
    if not (isinstance(repo, str) and _GITHUB.match(repo)):
        return (f"The page shows {len(keys)} matches for this game, but none as C this project can import: "
                "whoever published them hasn't shared their code.")
    return (f"The page's {len(keys)} matches for this game are links into {repo}, not C to import here (they use "
            "that repository's names and headers). To build on them, continue that decomp: New project, "
            f"Continue a community decomp, and enter {repo}.")


GAMES_KEPT_SECONDS = 300  # the page itself refreshes its list every five minutes
_GAME_ROW = re.compile(r'<tr><td><a href="/g/([0-9a-f]{40})">(.*?)</a></td><td>(.*?)</td><td>([\d.]+)%</td>'
                       r'<td>(\d+) of (\d+)</td>')
_games_kept: dict = {"at": 0.0, "url": "", "games": {}}


def _get_text(url: str) -> str:
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "decompdecomp"}),
                                    timeout=20, context=ssl_context()) as response:
            return response.read().decode("utf-8", "replace")
    except (OSError, ValueError) as error:
        raise NetworkError(f"Could not reach the progress page: {error}") from error


def published_games(url: str, *, get=_get, fetch=_get_text, now=time.monotonic) -> dict[str, dict]:
    """Every game on the progress page by its ROM's SHA-1 (the page's id for a game): its title there, how much of
    its code is matched (percent of bytes, as the page shows it), functions matched of all, and its page. Read from
    the page's games list for programs (`/api/games`); a page from before it had one (a 404) has its games table
    read instead, and a table that changed gives no games rather than wrong ones. Kept a few minutes: the ROM
    library asks each time it lists."""
    if _games_kept["url"] == url and now() - _games_kept["at"] < GAMES_KEPT_SECONDS:
        return _games_kept["games"]
    listed = get(url + "/api/games")
    if isinstance(listed, dict) and isinstance(listed.get("games"), list):
        found = {}
        for g in listed["games"]:
            sha1 = str(g.get("id") or "").lower() if isinstance(g, dict) else ""
            if not re.fullmatch(r"[0-9a-f]{40}", sha1):  # (a game published before ids were its ROM's)
                continue
            try:
                found[sha1] = {"title": str(g.get("title") or ""), "console": str(g.get("console") or ""),
                               "percent": float(g["percent"]), "matched": int(g["matched"]),
                               "functions": int(g["functions"]), "page": f"{url}/g/{sha1}"}
            except (KeyError, TypeError, ValueError):
                continue
    else:
        import html

        found = {}
        for sha1, title, console, percent, matched, functions in _GAME_ROW.findall(fetch(url + "/")):
            found[sha1] = {"title": html.unescape(title), "console": html.unescape(console), "percent": float(percent),
                           "matched": int(matched), "functions": int(functions), "page": f"{url}/g/{sha1}"}
    _games_kept.update(at=now(), url=url, games=found)
    return found


_C_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,119}")
_PLACEHOLDER = re.compile(r"(?:func|FUN|fn|sub|D|L)_(?:[0-9A-Fa-f]{6,8})(?:_[0-9A-Fa-f]+)?")


def published_names(url: str, sha1: str, *, get=_get) -> list[str]:
    """splat's symbol_addrs.txt lines for the functions the page's function map names in this game (its `functions`
    data: state, address, instructions, name, ...), so a new project of the same ROM starts with them. Only a name a
    C file can carry, at an address, that isn't a placeholder (`func_80001234`); an address or name the map lists
    twice is left out (two overlays at one address: which one a name belongs to isn't in the map). No size: an
    instruction count is bytes only where every instruction is four, and splat finds where each function ends."""
    rows = (get(f"{url}/g/{sha1}/data/functions") or {}).get("rows") or []
    named = [(r[1], r[3]) for r in rows if isinstance(r, list) and len(r) > 3 and isinstance(r[1], int)
             and not isinstance(r[1], bool) and 0 < r[1] <= 0xFFFFFFFF and isinstance(r[3], str)
             and _C_NAME.fullmatch(r[3]) and not _PLACEHOLDER.fullmatch(r[3])]
    addresses = _once([r[1] for r in rows if isinstance(r, list) and len(r) > 1 and isinstance(r[1], int)])
    names = _once([n for _, n in named])
    return [f"{name} = 0x{address:08X}; // type:func" for address, name in sorted(named)
            if address in addresses and name in names]


def _once(values: list) -> set:
    seen, twice = set(), set()
    for value in values:
        (twice if value in seen else seen).add(value)
    return seen - twice


def adopt(net, home: Path, slug: str, log, *, get=_get) -> dict:
    """Start a project from the matches others published for the same ROM. Every function is judged here, like
    an agent's attempt: only C that compiles to this game's exact bytes counts, so nothing on the page is trusted.
    A header is taken only for a file whose header this project has not changed since it was imported."""
    proj = net._project(slug)
    sha1 = rom_sha1(net, proj, net.cfg(proj))
    if not sha1:
        return {"matched": 0, "tried": 0}
    try:
        found = download(settings(home)["url"], sha1, get=get)
    except NetworkError as error:  # the page is down or busy: the import itself is fine
        log(f"Couldn't get matches from the page: {error}")
        return {"matched": 0, "tried": 0}
    if not found or not (found["functions"] or found["attempts"]):
        log(linked_matches(settings(home)["url"], sha1, get=get))
        return {"matched": 0, "tried": 0}
    pid, store = proj["id"], net.project_store(proj["id"])
    with store.tx() as db:
        for unit, header in found["headers"].items():
            versions = db.execute("SELECT count(*) AS n FROM context_versions WHERE project_id=? AND unit=?",
                                  (pid, unit)).fetchone()["n"]
            if versions <= 1:
                db.execute("INSERT INTO context_versions(project_id,version,header,agent_id,message,created_at,unit) "
                           "VALUES(?,?,?,?,?,?,?)", (pid, net._next_version(db, pid), header,
                                                     net.attribution_agent("decompile.wtf").id,
                                                     "from decompile.wtf", time.time(), unit))
    net._syms.pop(pid, None)
    agent = net.attribution_agent("decompile.wtf")
    check = getattr(log, "check_cancel", None)

    def rows():
        return {r["name"]: r for r in store.all(
            "SELECT name, vram, status, best_score FROM functions WHERE project_id=?", pid)}

    def here(f, now):
        name = f.get("name")
        if not (name in now and now[name]["vram"] == f.get("vram")):  # renamed here: its address says which
            same = [n for n, r in now.items() if r["vram"] == f.get("vram")]
            name = same[0] if len(same) == 1 else None
        return name if name and isinstance(f.get("code"), str) else None

    def judge(todo, what):
        done = 0
        log(f"{len(todo)} {what}: judging each here.")
        for i, (name, code) in enumerate(todo, 1):
            if check:
                check()
            try:
                done += bool(net.attempt(agent, name, code, slug).get("matched"))
            except (NetworkError, toolchains.ToolchainError):
                pass  # claimed by a helper meanwhile, or no verdict: left for them
            finally:
                with store.tx() as db:
                    db.execute("DELETE FROM claims WHERE agent_id=?", (agent.id,))
            if i % 25 == 0 or i == len(todo):
                log(f"{i}/{len(todo)} judged, {done} match here")
        return done

    now = rows()
    todo = [(n, f["code"]) for f in found["functions"] if (n := here(f, now)) and now[n]["status"] != "matched"]
    matched = judge(todo, "functions others matched in this game")
    # Then others' best attempts at what is still open, where one beats this project's own (lower is better):
    # the judge scores each again and keeps it only as a better starting point; it never counts as a match.
    now = rows()
    better = [(n, f["code"]) for f in found["attempts"] if (n := here(f, now)) and now[n]["status"] == "open"
              and (now[n]["best_score"] is None or f["score"] < now[n]["best_score"])]
    matched += judge(better, "best attempts by others that beat this project's own")
    after = rows()
    improved = sum(1 for n, _ in better if after[n]["status"] == "open" and after[n]["best_score"] is not None
                   and (now[n]["best_score"] is None or after[n]["best_score"] < now[n]["best_score"]))
    log(f"From decompile.wtf: {matched} functions match this game, {improved} start from a better attempt.")
    return {"matched": matched, "tried": len(todo) + len(better), "improved": improved}


def _ask(request: urllib.request.Request, who: str) -> dict:
    try:
        with urllib.request.urlopen(request, timeout=30, context=ssl_context()) as response:
            body = response.read()
    except urllib.error.HTTPError as error:
        said = error.read(200).decode("utf-8", "replace").strip()
        raise NetworkError(f"{who} refused: {said or error.code}.") from error
    except OSError as error:
        raise NetworkError(f"Could not reach {who.lower()}: {error}") from error
    try:
        data = json.loads(body) if body else {}
    except ValueError as error:
        raise NetworkError(f"{who} gave an answer that isn't JSON. Is the address right?") from error
    return data if isinstance(data, dict) else {}


class OutOfAllowance(NetworkError):
    """The page's database has used its day (Cloudflare D1's free allowance): nothing goes up until tomorrow, so a
    Publish all stops instead of failing each remaining game."""


RETRY = (429, 500, 502, 503, 504)  # the page's rate limit, or Cloudflare/D1 busy: wait, then send again
WAITS = (5, 15, 30, 60, 60, 120)


def _post(url: str, session: str, data: dict, *, wait=time.sleep) -> dict:
    """Publish all sends hundreds of requests a minute; a 429 halfway through a game left it with its first batch
    only, and at 0% on the page. A refusal the page means as "later" is waited out instead."""
    headers = {"Content-Type": "application/json", "User-Agent": "decompdecomp"}
    if session:
        headers["Authorization"] = f"Bearer {session}"
    body = json.dumps(data).encode()
    for pause in (*WAITS, None):
        try:
            return _ask(urllib.request.Request(url, data=body, method="POST", headers=headers), "The progress page")
        except NetworkError as error:
            code = getattr(error.__cause__, "code", None)
            if code == 507:
                raise OutOfAllowance(str(error)) from error
            if pause is None or code not in RETRY:
                raise
            wait(pause)
    return {}


def _github(url: str, form: dict) -> dict:
    return _ask(urllib.request.Request(url, data=urlencode(form).encode(), method="POST", headers={
        "Accept": "application/json", "User-Agent": "decompdecomp"}), "GitHub")


def sign_in(home: Path, log, *, post=_post, github=_github, config=None, wait=time.sleep) -> dict:
    """GitHub's device flow, then the page's own session. No scope is asked for: the page only learns who you are,
    and GitHub's token isn't kept here either."""
    url = settings(home)["url"]
    if config is None:
        config = _ask(urllib.request.Request(url + "/api/config", headers={"User-Agent": "decompdecomp"}),
                      "The progress page")
    client = config.get("client_id")
    if not client:
        raise NetworkError("Sign-in isn't set up on that page yet.")
    started = github("https://github.com/login/device/code", {"client_id": client, "scope": ""})
    code, device = started.get("user_code"), started.get("device_code")
    if not (code and device):
        raise NetworkError("GitHub didn't start the sign-in. Try again later.")
    log(f"Enter {code} at {DEVICE_PAGE}")
    interval = max(1, int(started.get("interval") or 5))
    for _ in range(int(started.get("expires_in") or 900) // interval):
        check = getattr(log, "check_cancel", None)
        if check:
            check()
        report = getattr(log, "progress", None)
        if report:
            report({"phase": "Waiting for you to approve on GitHub", "code": code})
        wait(interval)
        answer = github("https://github.com/login/oauth/access_token", {
            "client_id": client, "device_code": device,
            "grant_type": "urn:ietf:params:oauth:grant-type:device_code"})
        if token := answer.get("access_token"):
            session = post(url + "/api/session", "", {"access_token": token})
            if not session.get("session"):
                raise NetworkError("The progress page didn't sign you in. Try again.")
            with _lock:
                data = settings(home)
                data.update(url=url, session=session["session"], login=str(session.get("login") or ""))
                _write(Path(home) / "public-progress.json", data)
            log(f"Signed in as {session.get('login')}.")
            return {"login": session.get("login")}
        if answer.get("error") == "slow_down":
            interval += 5
        elif answer.get("error") != "authorization_pending":
            raise NetworkError("The sign-in was declined or ran out. Try again.")
    raise NetworkError("The sign-in ran out. Try again.")


def sign_out(home: Path, *, post=_post) -> None:
    data = settings(home)
    if data["session"]:
        try:
            post(data["url"] + "/api/signout", data["session"], {})
        except NetworkError:
            pass  # forgotten here either way
    with _lock:
        data = settings(home)
        data["session"] = data["login"] = ""
        _write(Path(home) / "public-progress.json", data)


def _batches(changed: list[dict], gone: list[str]):
    """Requests within the Worker's limits; always at least one, which carries the totals."""
    upsert, remove, size = [], [], 0
    for item in [*changed, *gone]:
        weight = len(json.dumps(item))
        if len(upsert) + len(remove) >= BATCH or (upsert and size + weight > BATCH_BYTES):
            yield upsert, remove
            upsert, remove, size = [], [], 0
        (remove if isinstance(item, str) else upsert).append(item)
        size += weight
    yield upsert, remove


def rom_sha1(net, proj: dict, cfg: dict) -> str:
    """The SHA-1 of the game a project decompiles: a ROM project's own record of it, else (a fork) the original in
    its folder. "" when there's none."""
    sha1 = str((cfg.get("rom") or {}).get("sha1") or "").lower()
    forks = getattr(net, "forks", net)  # (the app's network reaches forks through its fork engine)
    if not sha1 and cfg.get("kind") == "fork" and hasattr(forks, "get"):
        try:
            _, fp, fcfg = forks.get(proj["slug"])
            need = forks.needs(proj["slug"]) if hasattr(forks, "needs") else {}
            sha1 = fork_rom_sha1(Path(proj["root"]), consoles.get(fcfg.get("platform")), need, fp)
        except (NetworkError, OSError, KeyError, TypeError, ValueError):
            sha1 = ""
    return sha1 if re.fullmatch(r"[0-9a-f]{40}", sha1 or "") else ""


SKIPPED = {".git", "node_modules", "extracted", "expected", "asm", "src", "include", "assets", "tools"}
PICK_FILES = 20_000  # a folder's files looked at for its original


def fork_rom_sha1(root: Path, console, need: dict, fp=None) -> str:
    """A fork's original: the file its build reads when that is named and placed; else, in its folder, the file the
    console recognises as a game whose hash is one the project expects (an edition's `.sha1`); else the likeliest
    one (`baserom*` first, then outside `build/`, a decompressed image last); else the one hash the project expects,
    when it expects just one. A fork already built names no file to provide, and a fork's named edition isn't
    always the one placed."""
    def ident(path: Path) -> str:
        try:
            return (console.identity(path) or _file_sha1(path)).lower()
        except (OSError, ValueError):
            return ""

    expected: set[str] = set()
    if fp is not None and hasattr(console, "fork_game_versions"):
        try:
            expected = {str(v).lower() for v in console.fork_game_versions(fp).values() if v}
        except (OSError, ValueError, KeyError, TypeError):
            expected = set()
    if need.get("sha1"):
        expected.add(str(need["sha1"]).lower())
    named = root / need["path"] if need.get("path") else None
    if named and named.is_dir():
        named = max((f for f in named.iterdir() if f.is_file()), key=lambda f: f.stat().st_size, default=None)
    if named and named.is_file():
        return ident(named)
    candidates = []
    for i, path in enumerate(_walk(root)):
        if i >= PICK_FILES:
            break
        try:
            size = path.stat().st_size
            if size >= 1 << 20 and console.library_candidate(path, size):
                candidates.append(path)
        except OSError:
            continue
    def likely(path: Path):
        rel = path.relative_to(root).parts
        return ("decompress" in path.name.lower(), "build" in rel or ".decomp-wtf" in rel,
                not path.name.lower().startswith("baserom"), len(rel), -path.stat().st_size)
    hashes = [(p, ident(p)) for p in sorted(candidates, key=likely)]
    for _, digest in hashes:
        if digest in expected:
            return digest
    if hashes and not expected:
        return hashes[0][1]
    return next(iter(expected)) if len(expected) == 1 else (hashes[0][1] if hashes else "")


def _walk(root: Path):
    for folder, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in SKIPPED]
        for name in files:
            yield Path(folder) / name


def _rom_id(home: Path, data: dict, slug: str, sha1: str, log, post) -> dict:
    """A project's page is named by its game's SHA-1, so anyone can find a game's page from the ROM they have.
    A project with no ROM yet keeps its random id. A page already up under the old id is renamed on the site, not
    sent again."""
    project = data["projects"][slug]
    if not sha1 or project["id"] == sha1:
        return project
    if any(p.get("id") == sha1 for other, p in data["projects"].items() if other != slug):
        return project
    old = Path(home) / "public-progress" / f"{project['id']}.json"
    if old.exists():
        try:
            post(data["url"] + "/api/rename", data["session"], {"from": project["id"], "to": sha1})
        except NetworkError as error:
            log(f"The page keeps its old address: {error}")
            return project
        old.rename(old.with_name(f"{sha1}.json"))
    with _lock:
        fresh = settings(home)
        fresh["projects"].setdefault(slug, project)["id"] = sha1
        _write(Path(home) / "public-progress.json", fresh)
    project["id"] = sha1
    return project


def publish(net, home: Path, slug: str, log, *, post=_post, is_public=_is_public) -> dict:
    """Bring the page up to date with the project. Stopping keeps what was sent; the next run goes on."""
    data = settings(home)
    project = data["projects"].get(slug, {})
    if not (data["session"] and project.get("published")):
        raise NetworkError("Sign in with GitHub and publish this project first.")
    proj = net._project(slug)
    sha1 = rom_sha1(net, proj, net.cfg(proj))
    data, project = _remember_rom(home, slug, sha1)
    group = sorted(s for s, p in data["projects"].items() if sha1 and p.get("rom") == sha1)
    primary = next((s for s in group if data["projects"][s].get("id") == sha1), slug)
    if primary != slug:
        # Two projects of one ROM are one page: the first to take the ROM's address publishes both.
        _retire(home, data, slug, project, post, log)
        log(f"Published with {data['projects'][primary].get('title') or primary}, the same ROM.")
        configure(home, primary, published=True)
        return publish(net, home, primary, log, post=post, is_public=is_public)
    others = [s for s in group if s != slug]
    log("Checking the project's repository…")
    repo = repository(_folders(net, proj, net.cfg(proj)), is_public)
    game, functions = collect(net, slug, project.get("names", True), repo)
    for other in others:
        try:
            other_repo = repository(_folders(net, net._project(other), net.cfg(net._project(other))), is_public)
            _, theirs = collect(net, other, project.get("names", True), other_repo)
        except (NetworkError, OSError, ValueError) as error:
            log(f"  {other}'s matches weren't added: {error}")
            continue
        taken = set(_matched_at(net, slug).values())
        for key, at in _matched_at(net, other).items():
            if key in theirs and at not in taken and key not in functions:
                functions[key] = theirs[key]
    project = _rom_id(home, data, slug, sha1, log, post)
    game["id"] = project["id"]
    sent_path = Path(home) / "public-progress" / f"{project['id']}.json"
    remembered = _read(sent_path)
    # Another address has nothing yet.
    sent = remembered.get("functions", {}) if remembered.get("url") == data["url"] else {}
    kept = remembered.get("details", {}) if remembered.get("url") == data["url"] else {}
    digests = {k: hashlib.sha256(json.dumps(f, sort_keys=True).encode()).hexdigest()[:16] for k, f in functions.items()}
    changed = [functions[k] for k in functions if sent.get(k) != digests[k]]
    gone = [k for k in sent if k not in functions]
    total, done = len(changed) + len(gone), 0
    log(f"{len(changed)} new or changed matches to send, {len(gone)} to take down.")
    # A quiet project (no match changed, same totals and header chips) sends nothing at all: each such request
    # still rewrote the game's row and the day's history on the page, every 15 minutes, for nothing.
    totals = hashlib.sha256(json.dumps(game, sort_keys=True).encode()).hexdigest()[:16]
    quiet = not changed and not gone and kept.get("game") == totals
    batches, limited = ([] if quiet else list(_batches(changed, gone))), False
    for i, (upsert, remove) in enumerate(batches):
        _progress(log, done, total)
        last = i == len(batches) - 1
        answer = post(data["url"] + "/api/sync", data["session"],
                      {"game": game, "upsert": upsert, "remove": remove, "done": last}) or {}
        taken = upsert[:int(answer.get("accepted", len(upsert)))]
        sent.update({f["key"]: digests[f["key"]] for f in taken})
        for key in remove:
            sent.pop(key, None)
        done += len(taken) + len(remove)
        _write(sent_path, {"url": data["url"], "functions": sent, "details": kept})
        if len(taken) < len(upsert):
            limited = True
            break
    if not limited and not quiet:
        kept["game"] = totals
        _write(sent_path, {"url": data["url"], "functions": sent, "details": kept})
    if limited:  # today's allowance is used up: still take down what stopped matching, and have the page count
        rest = [k for k in gone if k in sent]
        for _, remove in _batches([], rest):
            post(data["url"] + "/api/sync", data["session"],
                 {"game": game, "upsert": [], "remove": remove, "done": True})
            for key in remove:
                sent.pop(key, None)
            _write(sent_path, {"url": data["url"], "functions": sent, "details": kept})
        log("Today's limit is reached: the rest go up on later days, until the page's owner verifies your account.")
    # The maps and the globals: sent whole, in parts, when they changed.
    for kind, text in details(net, slug, set(sent), project.get("names", True), others).items():
        digest = hashlib.sha256(text.encode()).hexdigest()[:16]
        if kept.get(kind) == digest:
            continue
        parts = [text[i:i + PART_CHARS] for i in range(0, len(text), PART_CHARS)]
        for i, part in enumerate(parts):
            post(data["url"] + "/api/sync", data["session"], {
                "game": game, "upsert": [], "remove": [], "done": False,
                "blob": {"kind": kind, "part": i, "parts": len(parts), "data": part}})
        kept[kind] = digest
        _write(sent_path, {"url": data["url"], "functions": sent, "details": kept})
    if net.is_rom(proj) and project.get("names", True) and repo["kind"] == "none":
        send_bundle(net, slug, data, game, set(sent), kept, post,
                    lambda: _write(sent_path, {"url": data["url"], "functions": sent, "details": kept}))
    _progress(log, done, total)
    with _lock:
        data = settings(home)
        published = sum(1 for k in functions if sent.get(k) == digests[k])
        data["projects"][slug]["last"] = (f"{published} of {len(functions)} matched functions published: today's limit is "
                                          "reached" if limited else f"{published} matched functions published")
        _write(Path(home) / "public-progress.json", data)
    return {"matched": len(functions), "published": published, "limited": limited, "repository": repo["kind"]}


def _progress(log, done: int, total: int) -> None:
    check = getattr(log, "check_cancel", None)
    if check:
        check()
    report = getattr(log, "progress", None)
    if report and total:
        report({"phase": "Publishing matches", "done": done, "total": total})


def remove(home: Path, slug: str, log=print, *, post=_post) -> dict:
    """Take the game and everything of it off the page, and stop publishing it."""
    data = settings(home)
    project = data["projects"].get(slug)
    if not project or not data["session"]:
        raise NetworkError("Sign in with GitHub first, to take a game of yours off the page.")
    post(data["url"] + "/api/remove", data["session"], {"id": project["id"]})
    (Path(home) / "public-progress" / f"{project['id']}.json").unlink(missing_ok=True)
    configure(home, slug, published=False)
    log("Removed from the page.")
    return {"removed": True}


def publish_all(net, home: Path, log, *, publish_one=None) -> dict:
    """Publish every project in the app, one after another, and keep each one published. A project that fails is
    reported and skipped; Stop keeps what was sent."""
    current = {"progress": {}}
    publish_one = publish_one or (lambda slug: publish(net, home, slug, _InProject(log, current)))
    if not settings(home)["session"]:
        raise NetworkError("Sign in with GitHub first.")
    projects = net.store.all("SELECT slug, name FROM projects ORDER BY name COLLATE NOCASE")
    done, failed = 0, []
    report = getattr(log, "progress", None)
    for i, p in enumerate(projects, 1):
        check = getattr(log, "check_cancel", None)
        if check:
            check()
        log(f"[{i}/{len(projects)}] {p['name']}")
        # The bar is the whole run, one equal share per project, filled by that project's own count; the status names
        # the project and how many there are, so a project's "117 / 117" doesn't read as the end of Publish all.
        project = {"step_name": "Project", "step": i, "steps": len(projects), "game": p["name"]}
        current["progress"] = project
        if report:
            report({"phase": "Publishing", **project})
        configure(home, p["slug"], published=True)
        try:
            publish_one(p["slug"])
            done += 1
        except OutOfAllowance:
            log(f"The page's database has used today's allowance. What was sent stays; run Publish all again "
                f"tomorrow (after midnight UTC) and it goes on from {p['name']}.")
            break
        except (NetworkError, OSError, ValueError) as error:
            failed.append(p["name"])
            log(f"  {p['name']} wasn't published: {error}")
    log(f"{done} of {len(projects)} projects published." + (f" Not published: {', '.join(failed)}." if failed else ""))
    return {"published": done, "failed": failed}


class _InProject:
    """Publish all's log as one project's publish sees it: its progress reports carry which project of how many."""

    def __init__(self, log, current: dict):
        self._log, self._current = log, current

    def __call__(self, *args, **kwargs):
        return self._log(*args, **kwargs)

    def __getattr__(self, name):
        return getattr(self._log, name)

    def progress(self, state: dict) -> None:
        report = getattr(self._log, "progress", None)
        if report:
            report({**state, **self._current["progress"]})


def start_automatic(net, home: Path, jobs, stop: threading.Event) -> None:
    """Published projects that are in use stay up to date. An idle project is not opened for this."""
    from .project_activity import active

    reviewing = [True]  # (until the page says this account isn't its owner)

    def run():
        while not stop.wait(EVERY_SECONDS):
            data = settings(home)
            if reviewing[0] and data["session"] and not jobs.active({"public-progress"}, None):
                def judge_contributions(log):
                    try:
                        review(net, home, log)
                    except NetworkError as error:
                        if "owner" in str(error):
                            reviewing[0] = False
                        raise
                try:
                    jobs.start("public-progress", judge_contributions, foreground=False)
                except ValueError:
                    return
            for slug, project in data["projects"].items():
                if project.get("published") and data["session"] and active(net, slug) \
                        and not jobs.active({"public-progress"}, slug):
                    try:
                        jobs.start("public-progress", lambda log, slug=slug: publish(net, home, slug, log),
                                   foreground=False, project=slug)
                    except ValueError:  # the app is closing or updating
                        return
    threading.Thread(target=run, daemon=True, name="public-progress").start()
