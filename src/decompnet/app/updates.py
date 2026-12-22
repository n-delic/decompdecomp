"""Updates: decompdecomp finds out when there's a newer version of itself and, once the user says yes, installs it
and restarts in place (same port, the window again; helper agents carry on afterwards).

Where updates come from depends on how decompdecomp was installed (install.json, written by the installer):
- "release": the newest release on GitHub (main's install.sh says which one), installed from its tag's archive
- "branch":  the newest commit of a branch on GitHub (for testing a branch before it's released), installed from
             GitHub's archive of that commit
Installing is `uv tool install --force` of the new version, then its `decomp setup` (new pinned tools), then the
running app becomes the new version with exec (the process and its port stay the same, and it opens its window again).
"""

from __future__ import annotations

import http.client
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from decompnet.hostenv import NO_WINDOW, find_uv

from .. import __version__, toolchains
from ..network import NetworkError
from . import build_info, edition, source_checkout, window

REPO = "RetroReversing/decompdecomp"
RECHECK = {"release": 3 * 3600, "branch": 15 * 60}  # GitHub allows 60 unauthenticated API calls an hour


def info_file() -> Path:
    """How this copy was installed. Outside uv's tool environment, which every install replaces."""
    return toolchains.data_dir() / "install.json"


def installed() -> dict:
    """How this copy was installed (install.json): from releases or from a branch, and its version."""
    try:
        data = json.loads(info_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    if not isinstance(data, dict) or data.get("channel") not in ("release", "branch"):
        data = {"channel": "release"}
    if data["channel"] == "branch" and data.get("branch") in ("", None, "main") and not data.get("track_branch"):
        # main is the release line: installed from a checkout of it, every commit (a website edit too) was offered
        # as an update; it updates on releases, as an install from the installer does
        data = {**data, "channel": "release", "branch": "", "commit": ""}
    if data["channel"] == "release" or not data.get("repo"):
        # The record lives in the per-user data folder that upstream decompdecomp shares with this fork (same
        # internal names). A Windows user who had upstream installed got its record, repo n-delic/decompdecomp:
        # this copy then fetched the MCP gateway (404) and its updates from upstream's releases. Releases always
        # come from this fork's repository; only a branch the user chose (configure_source) keeps its own.
        data = {**data, "repo": REPO}
    data["version"] = __version__
    return data


def record(channel: str, branch: str = "", commit: str = "", repo: str = REPO, *, track_branch: bool = False) -> dict:
    """Write how this copy was installed, for the next update check."""
    data = {"channel": channel if channel in ("release", "branch") else "release", "repo": repo or REPO,
            "branch": branch, "commit": commit, "track_branch": track_branch, "version": __version__, "t": time.time()}
    if data["channel"] == "release":
        data.update(branch="", commit="")
    info_file().parent.mkdir(parents=True, exist_ok=True)
    info_file().write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return data


def repository(value: str) -> str:
    """Only public GitHub repository identifiers; never credentials, arbitrary hosts or git arguments."""
    value = value.strip().rstrip('/')
    if value.startswith('https://github.com/'):
        value = value[len('https://github.com/'):]
    value = value.removesuffix('.git')
    if not re.fullmatch(r'[A-Za-z0-9_-]+/[A-Za-z0-9_.-]+', value) or value.split('/')[1] in ('.', '..'):
        raise ValueError('Enter a GitHub repository URL such as https://github.com/RetroReversing/decompdecomp.')
    return value


def configure_source(repo: str, branch: str = 'main') -> dict:
    repo = repository(repo)
    branch = branch.strip()
    if not BRANCH_NAME.fullmatch(branch) or '..' in branch or branch.startswith(('-', '/')):
        raise ValueError('Enter a valid branch name, for example main.')
    # Validate before replacing a working source; do not install or restart merely to save a preference.
    target = {**installed(), 'repo': repo, 'channel': 'branch', 'branch': branch, 'commit': ''}
    try:
        _check_branch(target)
    except (OSError, KeyError, ValueError) as e:
        raise ValueError(f'Could not check {repo} branch {branch}: {e}. The update source was not changed.') from None
    return record('branch', branch, repo=repo, track_branch=True)


def version_key(v: str) -> tuple[int, ...]:
    """(major, minor, patch, stage, n), so a pre-release comes before its release: 1.0.0-alpha (or 1.0.0a0, as
    Python spells it) < 1.0.0-beta.2 < 1.0.0rc1 < 1.0.0. Comparing only the numbers, an alpha never updated to its
    release. Fork revisions (-rr.N or Python's +rr.N) follow their base release."""
    m = re.match(r"\D*(\d+)(?:\.(\d+))?(?:\.(\d+))?(.*)", v.strip())
    if not m:
        return (0,)
    nums = tuple(int(x or 0) for x in m.group(1, 2, 3))
    fork = re.fullmatch(r"[-+]rr[.](\d+)", m.group(4).strip().lower())
    if fork:
        return nums + (3, int(fork.group(1)))
    pre = re.match(r"[-._]?(alpha|beta|rc|a|b|c)[-._]?(\d*)", m.group(4).strip().lower())
    stage = {"alpha": 0, "a": 0, "beta": 1, "b": 1, "rc": 2, "c": 2}[pre.group(1)] if pre else 3
    return nums + (stage, int(pre.group(2) or 0) if pre else 0)


def _get(url: str, timeout: float = 15) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": f"decompdecomp/{__version__} (update check)",
                                               "Accept": "application/vnd.github+json"})
    from ..https import ssl_context

    try:
        with urllib.request.urlopen(req, timeout=timeout, context=ssl_context()) as r:
            return r.read()
    except http.client.HTTPException as error:
        # A connection cut mid-answer (IncompleteRead) is not an OSError, so it ended the update-watch thread for good
        # (an error report): it is a failed check like any other network trouble.
        raise OSError(f"GitHub's answer was cut off ({type(error).__name__}). Try the update check again.") from error


def _json(url: str) -> dict:
    return json.loads(_get(url))


def _first_line(message: str) -> str:
    return (message or "").strip().splitlines()[0][:140] if (message or "").strip() else ""


DATED_TAG = re.compile(r"v\d{4}-[A-Za-z]{3}-\d{1,2}(?:st|nd|rd|th)?")


def _have(cur: dict) -> tuple[str, set[str]]:
    """The commit to compare GitHub's with, and every commit known to be installed. The running code's own (a
    packaged build's stamp, a checkout's HEAD) comes first: a release install records none, so a build of main a
    thousand commits past a dated release was offered that release as an update. The one an update recorded still
    counts as installed: on Windows an update in place can leave the previous build's stamp behind."""
    running, recorded = build_info.commit(), cur.get("commit") or ""
    return running or recorded, {running, recorded} - {""}


def _dated_release(cur: dict) -> dict | None:
    """The newest release when it is a dated snapshot of main (v2026-Dec-6th), which carries no new version number:
    it is an update when its commit is ahead of what is installed (_have, else this
    version's tag). None when the newest release is a version release, or GitHub can't say."""
    repo = cur["repo"]
    try:
        tag = _json(f"https://api.github.com/repos/{repo}/releases/latest").get("tag_name") or ""
        if not DATED_TAG.fullmatch(tag):
            return None
        head = _json(f"https://api.github.com/repos/{repo}/commits/{tag}")
        sha = head["sha"]
        have, known = _have(cur)
        base = have or f"v{cur['version']}"
        newer = sha not in known and _json(
            f"https://api.github.com/repos/{repo}/compare/{base}...{sha}").get("status") == "ahead"
    except (OSError, ValueError, KeyError, AttributeError):
        return None
    return {"available": newer, "latest": {"version": tag, "commit": sha,
                                           "date": head.get("commit", {}).get("committer", {}).get("date")},
            "notes": [_first_line(head.get("commit", {}).get("message", ""))] if newer else [],
            "link": f"https://github.com/{repo}/releases/tag/{tag}",
            "spec": f"decompnet @ https://github.com/{repo}/archive/refs/tags/{tag}.tar.gz"}


def _check_release(cur: dict) -> dict:
    dated = _dated_release(cur)
    if dated is not None:
        return dated
    text = _get(f"https://raw.githubusercontent.com/{cur['repo']}/main/site/public/install.sh").decode("utf-8", "replace")
    m = re.search(r'^VERSION="([^"]+)"', text, re.M)
    if not m:
        raise ValueError("decompdecomp didn't say which version is current")
    latest = m.group(1)
    newer = version_key(latest) > version_key(cur["version"])
    spec = f"decompnet @ https://github.com/{cur['repo']}/archive/refs/tags/v{latest}.tar.gz"
    return {"available": newer, "latest": {"version": latest, "commit": "", "date": None},
            "notes": [], "link": f"https://github.com/{cur['repo']}/commits/main", "spec": spec}


def _branch_version(repo: str, sha: str) -> str:
    try:
        text = _get(f"https://raw.githubusercontent.com/{repo}/{sha}/pyproject.toml").decode("utf-8", "replace")
        m = re.search(r'^version\s*=\s*"([^"]+)"', text, re.M)
        return m.group(1).replace("+rr.", "-rr.") if m else ""
    except (OSError, ValueError):
        return ""


def _check_branch(cur: dict) -> dict:
    repo, branch = cur["repo"], cur.get("branch") or "main"
    have, known = _have(cur)
    head = _json(f"https://api.github.com/repos/{repo}/commits/{urllib.parse.quote(branch, safe='')}")
    sha = head["sha"]
    notes: list[str] = []
    available = bool(sha) and sha not in known
    if available and have:
        try:  # what changed, and whether the branch is really ahead of what's installed (not behind it)
            cmp = _json(f"https://api.github.com/repos/{repo}/compare/{have}...{sha}")
            if cmp.get("status") in ("identical", "behind"):
                available = False
            notes = [_first_line(c["commit"]["message"]) for c in reversed(cmp.get("commits") or [])][:12]
        except (urllib.error.HTTPError, KeyError, ValueError):  # a commit GitHub doesn't know (never pushed)
            pass
    if available and not notes:
        notes = [_first_line(head["commit"]["message"])]
    return {"available": available,
            "latest": {"version": _branch_version(repo, sha) if available else cur["version"], "commit": sha,
                       "date": (head.get("commit") or {}).get("committer", {}).get("date")},
            "notes": [n for n in notes if n], "link": f"https://github.com/{repo}/commits/{branch}",
            "spec": f"decompnet @ https://github.com/{repo}/archive/{sha}.tar.gz"}


BRANCH_NAME = re.compile(r"^[A-Za-z0-9._/-]{1,100}$")


def switch_to(channel: str, branch: str = "") -> dict:
    """What check() says, for another source than this copy's: releases, or a branch's newest commit. Always
    "available": a source isn't newer or older, the user chose it (Settings, Get decompdecomp from)."""
    branch = branch.strip()
    if channel == "branch" and branch in ("", "main"):
        channel = "release"  # main is what releases are made from
    if channel not in ("release", "branch"):
        raise ValueError("get decompdecomp from releases or a branch")
    if channel == "branch" and (not BRANCH_NAME.match(branch) or ".." in branch):
        raise ValueError(f"{branch!r} isn't a branch name")
    cur = installed()
    target = {**cur, "channel": channel, "branch": branch if channel == "branch" else "", "commit": "",
              "version": "0"}  # (nothing installed from there: whatever it has is the one to install)
    out = {"current": target, "error": None, "checked": time.time(), "can_apply": can_apply()[0],
           "why_not": can_apply()[1]}
    try:
        out.update(_check_branch(target) if channel == "branch" else _check_release(target))
    except urllib.error.HTTPError as e:
        raise ValueError(f"there's no branch {branch} on GitHub" if e.code in (404, 422) and channel == "branch"
                         else f"GitHub didn't answer ({e.code}): try again in a minute") from None
    except (OSError, KeyError) as e:
        raise ValueError(f"couldn't reach GitHub: {e}") from None
    return {**out, "available": True}


def check() -> dict:
    """What's installed, what's newest, and whether that's an update (network: GitHub or decompdecomp)."""
    cur = installed()
    out = {"current": cur, "available": False, "latest": None, "notes": [], "link": None, "error": None,
           "checked": time.time(), "can_apply": can_apply()[0], "why_not": can_apply()[1]}
    try:
        out.update(_check_branch(cur) if cur["channel"] == "branch" else _check_release(cur))
    except (OSError, ValueError, KeyError) as e:
        out["error"] = f"couldn't check for updates: {e}"
    return out


def uv() -> str | None:
    """Where uv is, which installs updates: on PATH, or where its installer puts it."""
    return find_uv()


def can_apply() -> tuple[bool, str]:
    if (package := os.environ.get("DECOMP_PACKAGE")) and package != "windows":
        kind = {"appimage": "an AppImage", "rpm": "an .rpm", "macos": "a macOS app"}.get(package, "a .deb")
        return False, f"this decompdecomp was installed as {kind}: download the new one from https://github.com/{REPO}/releases"
    if edition.DEV:  # installing a release from a checkout would put a second, installed app beside it
        return False, "this is a development copy (a git checkout): update it with git pull"
    if not uv():
        return False, "uv isn't installed here, so decompdecomp can't update itself: run the installer again"
    return True, ""


def install(found: dict, log=print) -> dict:
    """Install the version check() found. Returns the new install info (not yet the running version)."""
    ok, why = can_apply()
    if not ok:
        raise RuntimeError(why)
    cur = found["current"]
    log(f"installing decompdecomp {found['latest'].get('version') or ''}".rstrip()
        + (f" ({cur.get('branch')} @ {found['latest']['commit'][:7]})" if cur["channel"] == "branch" else ""))
    # uv tool install replaces the whole environment, including the running python.exe on Windows. Updating its
    # packages instead keeps that executable and the tool's launcher in place; dependencies change only as needed.
    if sys.platform == "win32":
        cmd = [uv(), "pip", "install", "--python", sys.executable]
        if os.environ.get("DECOMP_PACKAGE") == "windows":
            packages = Path(sys.executable).resolve().parent.parent / "packages"
            cmd.extend(["--target", str(packages)])
        cmd.extend(["--reinstall-package", "decompnet", found["spec"]])
    else:
        cmd = [uv(), "tool", "install", "--force", "--python", "3.12", found["spec"]]
    _stream(cmd, log, "installing the update failed")
    if os.environ.get("DECOMP_PACKAGE") == "windows":
        launcher = Path(sys.executable).resolve().parent.parent / "decomp-launch.pyw"
        decomp = [sys.executable, str(launcher)]
    else:
        bindir = subprocess.run([uv(), "tool", "dir", "--bin"], capture_output=True, text=True,
                                creationflags=NO_WINDOW).stdout.strip()
        command = Path(bindir) / ("decomp.exe" if sys.platform == "win32" else "decomp") if bindir else None
        if not command or not command.exists():
            raise RuntimeError("the update was installed, but its decomp command isn't there")
        decomp = [str(command)]
    log("getting the tools this version needs")
    _stream([*decomp, "setup"], log, "setting up the new version's tools failed")
    data = {"channel": cur["channel"], "repo": cur.get("repo") or REPO, "branch": cur.get("branch") or "",
            "commit": found["latest"].get("commit") or "", "track_branch": cur.get("track_branch", False), "version": found["latest"].get("version") or "",
            "t": time.time()}
    info_file().parent.mkdir(parents=True, exist_ok=True)
    info_file().write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return data


def _stream(cmd: list[str], log, failure: str) -> None:
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                            text=True, encoding="utf-8", errors="replace", env=dict(os.environ, NO_COLOR="1"), creationflags=NO_WINDOW)
    tail: list[str] = []
    for line in proc.stdout:
        line = line.rstrip()
        if line:
            tail = (tail + [line])[-20:]
            log(f"  {line}")
    if proc.wait() != 0:
        raise RuntimeError(f"{failure} (exit code {proc.returncode}): {' / '.join(tail[-3:])}")


# Set by `decomp serve` (cli._serve): run just before the process is replaced, to give the terminal back from the
# TUI (tui.release). (The restarted process is `decomp serve` again: cli.run put DECOMP_SERVE in the environment.)
BEFORE_EXEC = None


def restart(port: int, secret: str, window: bool, *, home=None) -> None:
    """Become the newly installed version: same process, same port and secret, and the window again when it was
    open (the old one closes as this process is replaced). Never returns."""
    env = dict(os.environ, DECOMP_RESTART=json.dumps({"port": port, "secret": secret, "window": window}))
    if home is not None:
        env['DECOMP_HOME'] = str(home)
        state = json.loads(env['DECOMP_RESTART']);state['switch_home'] = True
        env['DECOMP_RESTART'] = json.dumps(state)
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.flush()
        except (OSError, ValueError, AttributeError):
            pass
    if BEFORE_EXEC is not None:
        BEFORE_EXEC()
    argv = [sys.executable, "-m", "decompnet.app.cli", "--port", str(port)]
    if not Path(sys.executable).exists():  # the environment moved: its decomp command starts the same way
        bindir = subprocess.run([uv() or "uv", "tool", "dir", "--bin"], capture_output=True, text=True, creationflags=NO_WINDOW).stdout.strip()
        argv = [str(Path(bindir) / ("decomp.exe" if sys.platform == "win32" else "decomp")), "--port", str(port)]
    os.execve(argv[0], argv, env)


class Updater:
    """The app's update state: the last check (cached) and an update being installed."""

    def __init__(self, before_restart, port: int, secret: str, restart_failed=None):
        self.before_restart, self.port, self.secret = before_restart, port, secret
        self.restart_failed = restart_failed  # `decomp serve`: the TUI was closed for a restart that didn't come
        self.last: dict | None = None
        self.job = {"state": "idle", "log": [], "error": None}
        self._lock = threading.Lock()
        self.checkout = source_checkout.Checkout()

    def set_source(self, repo: str, branch: str) -> dict:
        with self._lock:
            if self.job['state'] in ('installing', 'restarting', 'switching-directory'):
                raise ValueError('Wait for the current update to finish before changing its source.')
            source = configure_source(repo, branch)
            self.last = None
            return source

    def status(self, refresh: bool = False) -> dict:
        cur = self.last
        channel = installed()["channel"]
        if refresh or cur is None or time.time() - cur.get("checked", 0) > RECHECK[channel]:
            self.last = cur = check()
        return {**cur, "job": {k: (v[-200:] if k == "log" else v) for k, v in self.job.items()}}

    def apply(self, channel: str = "", branch: str = "") -> None:
        """Install the update in the background, then restart into it. `channel` (and `branch`): another source
        instead, from then on followed by updates (switch_to)."""
        with self._lock:
            if self.job["state"] in ("installing", "restarting", "switching-directory"):
                return
            # never the cached check: on a branch that moved since, it names an older commit than the newest
            found = self.last = switch_to(channel, branch) if channel else check()
            if not found.get("available"):
                raise ValueError(found.get("error") or "decompdecomp is up to date")
            ok, why = can_apply()
            if not ok:
                raise ValueError(why)
            self.job = {"state": "installing", "log": [], "error": None}

        def log(line: str) -> None:
            self.job["log"].append(str(line))

        def run() -> None:
            try:
                install(found, log=log)
            except (OSError, RuntimeError, subprocess.SubprocessError) as e:
                self.job.update(state="error", error=str(e))
                return
            self._relaunch()

        threading.Thread(target=run, daemon=True, name="update").start()

    def _relaunch(self, installed: bool = True) -> None:
        """Become the version on disk (a thread of its own calls this): preserve work, then replace this process."""
        self.job["state"] = "restarting"
        self.job["log"].append("restarting decompdecomp")
        time.sleep(1)  # the page sees "restarting" before the server goes away
        self._build_repair_library()
        try:
            self.before_restart()
            restart(self.port, self.secret, window.is_open())
        except (OSError, NetworkError) as e:  # still the old version: say so (`decomp` starts the new one)
            if self.restart_failed is not None:
                self.restart_failed()
            self.job.update(state="error", error=f"{'the update is installed, but ' if installed else ''}restarting failed ({e}): "
                                                   "quit decompdecomp and start it again")

    def _build_repair_library(self) -> None:
        """Build the pinned Rust repair library before anything stops, while the app keeps working, so the process the restart
        starts loads it. Built behind the new process instead, it took a second restart to use. A failed build only costs speed:
        the restart goes on, and the new process builds it behind itself as before."""
        from . import native_library
        try:
            if not native_library.repair_library_outdated():
                return
            self.job["log"].append("building the Rust repair library for this version first (a few minutes; work goes on meanwhile)")
            built = native_library.ensure_repair_library()
            self.job["log"].append("the Rust repair library is ready" if built else
                                   "the Rust repair library could not be built now; the app builds it after it starts")
        except Exception as error:  # noqa: BLE001 - an optional speed-up must never stop a restart
            self.job["log"].append(f"the Rust repair library could not be built now ({error}); the app builds it after it starts")

    def restart_now(self) -> bool:
        """Restart into the code on disk without installing anything (a checkout after `git pull`/`uv sync`).
        False when an update or restart is already under way."""
        with self._lock:
            if self.job["state"] in ("installing", "restarting", "switching-directory"):
                return False
            self.job = {"state": "restarting", "log": [], "error": None}
        threading.Thread(target=self._relaunch, args=(False,), daemon=True, name="restart").start()
        return True
