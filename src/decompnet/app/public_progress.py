"""A project's matched functions on the owner's public progress page, for the projects they chose.

The page is a Cloudflare Worker of the owner's own: its address and upload token are typed into the app, and nothing
is sent until a project is published. Only matched functions go: name and size (no name for "numbers only"), never
assembly or unmatched functions. A function links to its file when the project's GitHub repository is public and the
file is pushed; a project with no repository sends the C; a private one, or one hosted elsewhere, sends neither.

After the first time only what changed is sent. What the page already has is kept here, a digest per function."""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import threading
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from urllib.parse import quote

from ..hostenv import NO_WINDOW
from ..https import ssl_context
from ..network import SET_ASIDE, NetworkError
from . import saves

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
    data.setdefault("url", "")
    data.setdefault("token", "")
    data.setdefault("projects", {})
    return data


def status(home: Path, slug: str) -> dict:
    """What the project's card shows. Never the token."""
    data = settings(home)
    project = data["projects"].get(slug, {})
    return {"url": data["url"], "has_token": bool(data["token"]), "published": bool(project.get("published")),
            "names": project.get("names", True), "page": f"{data['url']}/g/{project['id']}" if project.get("id") else "",
            "last": project.get("last", "")}


def configure(home: Path, slug: str, *, url: str | None = None, token: str | None = None,
              published: bool | None = None, names: bool | None = None) -> None:
    with _lock:
        data = settings(home)
        if url is not None:
            url = url.strip().rstrip("/")
            if url and not re.match(r"https://[^/\s]+$|http://(127\.0\.0\.1|localhost)(:\d+)?$", url):
                raise NetworkError("Enter the page's address, like https://decompdecomp-progress.you.workers.dev")
            data["url"] = url
        if token:  # an empty box keeps the saved one
            data["token"] = token.strip()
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
        if branch:
            tracked = set((_git(root, "ls-tree", "-r", "--name-only", upstream) or "").splitlines())
            changed = set((_git(root, "diff", "--name-only", upstream) or "").splitlines())
            prefix = (_git(folder, "rev-parse", "--show-prefix") or "").strip()
            for path in tracked - changed:
                link = f"{address}/blob/{quote(branch)}/{quote(path)}"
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
    game = {"title": str(proj["name"])[:200], "platform": str(cfg.get("platform") or "")[:40],
            "repo": repo.get("url", ""), "functions": totals["n"], "bytes": totals["bytes"]}
    return game, functions


def _post(url: str, token: str, data: dict) -> None:
    request = urllib.request.Request(url, data=json.dumps(data).encode(), method="POST", headers={
        "Content-Type": "application/json", "Authorization": f"Bearer {token}", "User-Agent": "decompdecomp"})
    try:
        with urllib.request.urlopen(request, timeout=30, context=ssl_context()):
            pass
    except urllib.error.HTTPError as error:
        why = "the upload token is wrong" if error.code == 401 else f"it answered {error.code}"
        raise NetworkError(f"The progress page refused the upload: {why}.") from error
    except OSError as error:
        raise NetworkError(f"Could not reach the progress page: {error}") from error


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


def publish(net, home: Path, slug: str, log, *, post=_post, is_public=_is_public) -> dict:
    """Bring the page up to date with the project. Stopping keeps what was sent; the next run goes on."""
    data = settings(home)
    project = data["projects"].get(slug, {})
    if not (data["url"] and data["token"] and project.get("published")):
        raise NetworkError("Enter the page's address and upload token, and publish this project, first.")
    proj = net._project(slug)
    log("Checking the project's repository…")
    repo = repository(_folders(net, proj, net.cfg(proj)), is_public)
    game, functions = collect(net, slug, project.get("names", True), repo)
    game["id"] = project["id"]
    sent_path = Path(home) / "public-progress" / f"{project['id']}.json"
    remembered = _read(sent_path)
    # Another address has nothing yet.
    sent = remembered.get("functions", {}) if remembered.get("url") == data["url"] else {}
    digests = {k: hashlib.sha256(json.dumps(f, sort_keys=True).encode()).hexdigest()[:16] for k, f in functions.items()}
    changed = [functions[k] for k in functions if sent.get(k) != digests[k]]
    gone = [k for k in sent if k not in functions]
    total, done = len(changed) + len(gone), 0
    log(f"{len(changed)} new or changed matches to send, {len(gone)} to take down.")
    batches = list(_batches(changed, gone))
    for i, (upsert, remove) in enumerate(batches):
        _progress(log, done, total)
        post(data["url"] + "/api/sync", data["token"],
             {"game": game, "upsert": upsert, "remove": remove, "done": i == len(batches) - 1})
        sent.update({f["key"]: digests[f["key"]] for f in upsert})
        for key in remove:
            sent.pop(key, None)
        done += len(upsert) + len(remove)
        _write(sent_path, {"url": data["url"], "functions": sent})
    _progress(log, done, total)
    with _lock:
        data = settings(home)
        data["projects"][slug]["last"] = f"{len(functions)} matched functions published"
        _write(Path(home) / "public-progress.json", data)
    return {"matched": len(functions), "sent": total, "repository": repo["kind"]}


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
    if not project or not data["url"]:
        raise NetworkError("This project isn't on the page.")
    post(data["url"] + "/api/remove", data["token"], {"id": project["id"]})
    (Path(home) / "public-progress" / f"{project['id']}.json").unlink(missing_ok=True)
    configure(home, slug, published=False)
    log("Removed from the page.")
    return {"removed": True}


def start_automatic(net, home: Path, jobs, stop: threading.Event) -> None:
    """Published projects that are in use stay up to date. An idle project is not opened for this."""
    from .project_activity import active

    def run():
        while not stop.wait(EVERY_SECONDS):
            data = settings(home)
            for slug, project in data["projects"].items():
                if project.get("published") and data["token"] and active(net, slug) \
                        and not jobs.active({"public-progress"}, slug):
                    try:
                        jobs.start("public-progress", lambda log, slug=slug: publish(net, home, slug, log),
                                   foreground=False, project=slug)
                    except ValueError:  # the app is closing or updating
                        return
    threading.Thread(target=run, daemon=True, name="public-progress").start()
