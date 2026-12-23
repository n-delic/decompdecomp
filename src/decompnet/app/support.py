"""What the local server and its routes share: background jobs, the settings file, and the small helpers
routes use to turn requests into work."""

from __future__ import annotations

import json
import logging.handlers
import os
import subprocess
import sys
import threading
import time
import traceback
import uuid
from importlib import resources
from pathlib import Path

from .. import hostenv, toolchains
from ..agents import get as agent_kind
from ..agents import kind_id
from ..agents.api import API_PRESETS, endpoint_entry
from ..network import NetworkError
from ..rom import RomError
from . import workers
from .agents import PER_SESSION
from .progress import RECHECK_MINUTES

MAX_DISC = 16 * 1024 * 1024 * 1024  # dual-layer DVD and then some


LOG_BYTES, LOG_BACKUPS = 5 << 20, 4
TOOL_SAID_CHARS = 400  # the end of what a failed tool said, in its job's error
DETAILS_CHARS, TRACE_CHARS = 6000, 4000  # what a failed job keeps of a tool's output and of the Python trace
JOB_ID_CHARS = 12
# A job's log is sent whole on every poll. A long-running pass logs one line per function, forever: one reached 1.6
# million lines (200 MB), so each poll took seconds and the window's progress bars froze. The file log keeps everything.
JOB_LOG_LINES = 5000
MAX_FINISHED_JOBS = 128  # completed/cancelled/errored jobs retained in memory for polling
MIN_CONTEXT_TOKENS = 2048  # an endpoint's context is at least this: the work prompt alone needs about that
MAX_SESSIONS = 32  # helpers on one endpoint at once, at most


def recent_log(path, *, lines=30, chars=6000):
    """A bounded local diagnostic tail; never read a growing log in its entirety."""
    if path is None:return ''
    try:
        with Path(path).open('rb') as stream:
            stream.seek(0,2)
            size=stream.tell();stream.seek(max(0,size-65536))
            tail=stream.read(65536).decode('utf-8',errors='replace')
        return '\n'.join(tail.splitlines()[-lines:])[-chars:]
    except OSError:return ''


def file_log(path: Path) -> logging.Logger:
    """decompdecomp's log (logs/decomp.log in its data folder), always on: every job and what it said, decompdecomp's
    own debug messages, the web server's and the libraries' warnings, and every uncaught error in any thread with its
    traceback. The app once quit at start without a word (the tray's import path broke the web server), and finding
    out meant guessing: whatever goes wrong is in this file."""
    logger = logging.getLogger("decompdecomp")
    root = logging.getLogger()
    if any(getattr(h, "baseFilename", None) == str(path) for h in root.handlers):
        return logger
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        handler = logging.handlers.RotatingFileHandler(path, maxBytes=LOG_BYTES, backupCount=LOG_BACKUPS, encoding="utf-8")
    except OSError:
        return logger
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s [%(name)s %(threadName)s] %(message)s"))
    root.addHandler(handler)
    root.setLevel(logging.INFO)  # the libraries' debug chatter (httpx, mcp) would bury the app's own
    logger.setLevel(logging.DEBUG)
    logger.propagate = True

    def uncaught(kind, value, tb):
        logger.critical("uncaught error", exc_info=(kind, value, tb))
        sys.__excepthook__(kind, value, tb)
    sys.excepthook = uncaught
    threading.excepthook = lambda a: logger.critical("uncaught error in thread %s", a.thread.name if a.thread else "?",
                                                     exc_info=(a.exc_type, a.exc_value, a.exc_traceback))
    return logger


def _tool_of(cmd) -> str:
    """The program a command ran (past a systemd-run wrapper), by name."""
    argv = [str(a) for a in cmd] if isinstance(cmd, (list, tuple)) else str(cmd).split()
    if "--" in argv and Path(argv[0]).name.startswith("systemd-run"):
        argv = argv[argv.index("--") + 1:]
    return Path(argv[0]).name if argv else "a tool"


def job_error(e: BaseException, log_path: Path | None = None) -> str:
    """What to tell the user when a job fails: why, in words, for every kind of failure."""
    if isinstance(e, subprocess.TimeoutExpired):
        mins = max(1, round((e.timeout or 0) / 60))
        return (f"{_tool_of(e.cmd)} took longer than {mins} minute{'s' if mins != 1 else ''} and was stopped. "
                "A very big game can need more: please report it, with the log")
    if isinstance(e, subprocess.CalledProcessError):
        said = e.stderr or e.output or ""  # what the command said, so the error shows why
        said = (said.decode("utf-8", "replace") if isinstance(said, bytes) else said).strip()
        return f"{_tool_of(e.cmd)} failed ({e.returncode})" + (f": {said[-TOOL_SAID_CHARS:]}" if said else "")
    from ..storage_errors import message as storage_error
    if storage := storage_error(e):  # a full disk is the user's to free, not the app's fault
        return storage
    if isinstance(e, MemoryError):
        return "this computer ran out of memory: close other programs and try again"
    if isinstance(e, (NetworkError, RomError, toolchains.ToolchainError, ValueError, RuntimeError, OSError)):
        return str(e) or type(e).__name__
    where = f" (the log: {hostenv.shown_path(log_path)})" if log_path else ""
    return (f"something went wrong inside decompdecomp ({type(e).__name__}: {e}). That's a bug: please report it with "
            f"the log{where}")


class JobLock:
    """Track the registry owner so a stalled request can report its stack."""

    def __init__(self):
        self._lock = threading.RLock()
        self.owner = None
        self._depth = 0

    def __enter__(self):
        self._lock.acquire()
        self.owner = threading.get_ident()
        self._depth += 1

    def __exit__(self, *exc):
        self._depth -= 1
        if not self._depth:
            self.owner = None
        self._lock.release()


class Jobs:
    """Background work the GUI can follow: imports and installs. A job always ends: done, or an error that says why
    (never `running` forever because of an error nobody caught). Everything goes to the log file too."""

    def __init__(self, log_path: Path | None = None):
        self.jobs: dict[str, dict] = {}
        self.cancel_events: dict[str, threading.Event] = {}
        self.foreground_events: dict[str, threading.Event] = {}
        self._lock = JobLock()  # Reservations may reenter through start(). Keep this lock free of I/O.
        self.log_path = log_path
        self.logger = file_log(log_path) if log_path else logging.getLogger("decompdecomp")

    def active(self, kinds, project=None):
        """Small server-owned snapshot for a returning panel; never include large logs/results. With `project`, only
        that project's job (one started for it, `start(project=...)`)."""
        with self._lock:
            job=next((j for j in reversed(self.jobs.values())
                      if j['kind'] in kinds and j['state']=='running'
                      and (project is None or j.get('activity_project')==project)),None)
            if job is None:return None
            return {key:job[key] for key in ('id','kind','state','progress') if key in job}

    def check_start(self) -> None:
        """Reject work before receiving a large upload when a source update is taking over."""
        with self._lock:
            if getattr(self, 'closing', False):
                raise ValueError('decompdecomp is shutting down. Reopen the app before starting work.')
            if getattr(self, 'source_update_pending', False):
                raise ValueError('A source update is queued. Wait for restart or cancel it before starting another job.')

    def shutdown(self):
        """Stop job admission and signal all jobs before any slow cleanup."""
        self.closing=True
        for cancel in list(self.cancel_events.values()):cancel.set()

    def _trim_finished(self) -> None:
        """Evict oldest completed/cancelled/failed jobs beyond MAX_FINISHED_JOBS (caller holds self._lock)."""
        finished = [jid for jid, job in self.jobs.items() if job.get("state") != "running"]
        excess = len(finished) - MAX_FINISHED_JOBS
        if excess <= 0:
            return
        for jid in finished[:excess]:
            self.jobs.pop(jid, None)
            self.cancel_events.pop(jid, None)
            self.foreground_events.pop(jid, None)

    def start(self, kind: str, fn, *, foreground=True, project=None, include_recent_log=True, cleanup=None, cancel_message="Opening the saved project was cancelled.") -> str:
        """Start a user job immediately; automatic callers opt into background scheduling."""
        with self._lock:
            self.check_start()
            self._trim_finished()
            jid = uuid.uuid4().hex[:JOB_ID_CHARS]
            job = {"id": jid, "kind": kind, "state": "running", "log": [], "result": None, "error": None, "t": time.time()}
            from .project_activity import current_project
            job['activity_project'] = project or current_project.get()
            interactive=self.foreground_events[jid]=threading.Event()
            if foreground:interactive.set()
            job["foreground"]=foreground
            cancel = self.cancel_events[jid] = threading.Event()
            self.jobs[jid] = job
            if getattr(self, "closing", False):cancel.set()  # admission may have closed during reservation
        logger = self.logger

        def log(line: str) -> None:
            check_cancel()
            lines = job["log"]
            lines.append(str(line))
            if len(lines) > JOB_LOG_LINES * 2:
                del lines[:-JOB_LOG_LINES]  # trim in batches, so a busy job doesn't pay for it on every line
            logger.info("[%s %s] %s", kind, jid[:6], line)

        def check_cancel() -> None:
            if cancel.is_set():
                raise RuntimeError(cancel_message)

        def progress(value: dict) -> None:
            check_cancel()
            # Replace the snapshot so polling never sees a partially updated set of counters.
            job["progress"] = dict(value)

        log.progress = progress
        log.check_cancel = check_cancel
        log.cancel_event = cancel

        def progress(values: dict) -> None:
            job["progress"] = dict(values)

        log.progress = progress

        def run():
            job["thread_id"] = threading.get_native_id()
            try:
                logger.info("job %s %s started", kind, jid)
                try:
                    check_cancel()
                    from ..compiler import background_thread
                    if not interactive.is_set():background_thread()
                    from . import maintenance
                    from .purpose_work import owner
                    with maintenance.foreground(interactive), owner(job.get('activity_project'), lambda:self.cancel(jid), check_cancel):
                        result = fn(log)
                finally:
                    if cleanup is not None:
                        cleanup(cancel.is_set())
                with self._lock:
                    check_cancel()
                    if len(job["log"]) > JOB_LOG_LINES:
                        del job["log"][:-JOB_LOG_LINES]
                    job["result"] = result
                    job["state"] = "done"
                    self._trim_finished()
                logger.info("job %s %s done in %.0fs", kind, jid, time.time() - job["t"])
            except BaseException as e:  # noqa: BLE001  a job must end, whatever went wrong
                if cancel.is_set():
                    with self._lock:
                        if len(job["log"]) > JOB_LOG_LINES:
                            del job["log"][:-JOB_LOG_LINES]
                        job["error"] = cancel_message
                        job["state"] = "cancelled"
                        self._trim_finished()
                    logger.info("job %s %s cancelled", kind, jid)
                    return
                if getattr(e, "details", None):  # what the tool said, in full
                    job["trace"] = str(e.details)[-DETAILS_CHARS:]
                elif not isinstance(e, (NetworkError, RomError, ValueError)):
                    job["trace"] = traceback.format_exc()[-TRACE_CHARS:]
                job["error"] = job_error(e, self.log_path)
                logger.error("job %s %s failed: %s\n%s", kind, jid, job["error"], traceback.format_exc())
                tail=recent_log(self.log_path) if include_recent_log else ""
                details=job.get('trace','')
                if details and details.strip() not in tail:
                    job['log'].extend(['Failure details:',*details.splitlines()])
                if tail:job['log'].extend(['Recent application log:',*tail.splitlines()])
                with self._lock:
                    if len(job["log"]) > JOB_LOG_LINES:
                        del job["log"][:-JOB_LOG_LINES]
                    job['state']='error'  # Publish only after diagnostic lines are ready for the UI.
                    self._trim_finished()
                if isinstance(e, (KeyboardInterrupt, SystemExit)):
                    raise
        threading.Thread(target=run, daemon=True, name=f"job-{kind}").start()
        return jid

    def promote(self, jid: str) -> bool:
        """A deliberate action wakes an existing automatic job without duplicating it."""
        with self._lock:
            job=self.jobs.get(jid)
            if not job or job['state']!='running':return False
            if not job.get('foreground'):
                job['log'].append('User requested this action; starting without background maintenance delays.')
            job['foreground']=True
            self.foreground_events[jid].set()
            return True

    def cancel(self, jid: str) -> bool:
        with self._lock:
            job = self.jobs.get(jid)
            if not job or job["state"] != "running":
                return False
            self.cancel_events[jid].set()
            return True


class Settings:
    def __init__(self, path: Path):
        self.path = path
        try:
            self.data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.data = {}
        if not isinstance(self.data.get("endpoints"), list):  # one saved "api" before 0.10.1: the first endpoint
            old = self.data.get("api") if isinstance(self.data.get("api"), dict) else {}
            self.data["endpoints"] = [endpoint_entry(old | {"id": "e1"})] if old.get("base_url") or old.get("provider") else []

    _lock = threading.Lock()

    def save(self) -> None:
        """Whole or not at all: helpers' threads and the page save at once, and a file two writes had garbled was read
        back as empty settings (endpoints, budget, the helpers to resume)."""
        with self._lock:
            text = json.dumps(self.data, indent=2)
            tmp = self.path.with_name(self.path.name + ".tmp")
            tmp.write_text(text, encoding="utf-8")
            try:
                os.chmod(tmp, 0o600)
            except OSError:
                pass
            os.replace(tmp, self.path)

    def accounts(self) -> list[dict]:
        return [a for a in self.data.get("agent_accounts") or [] if isinstance(a, dict) and a.get("id")]

    def account(self, aid: str) -> dict | None:
        return next((a for a in self.accounts() if a["id"] == aid), None)

    def save_account(self, data: dict) -> dict:
        """#45: save a named sign-in's directory, leaving login and credential storage to the CLI."""
        current = self.account(str(data.get("id") or ""))
        if data.get("id") and current is None:
            raise ValueError("That account was removed. Add a new account instead.")
        kind = agent_kind(str((current or data).get("kind") or ""))
        if not kind.uses_accounts:
            raise ValueError("This agent does not support named accounts.")
        name = str(data.get("name") or "").strip()
        if not name or len(name) > 80:
            raise ValueError("Give the account a name of 1 to 80 characters.")
        if any(a["kind"] == kind.id and a["name"].casefold() == name.casefold()
               and a is not current for a in self.accounts()):
            raise ValueError("An account already has that name. Choose another name.")
        if current is not None:
            if data.get("config_dir") and str(data["config_dir"]) != current["config_dir"]:
                raise ValueError("An account's directory cannot change. Add a new account for that directory.")
            current["name"] = name
            return current
        seq = int(self.data.get("account_seq") or 0) + 1
        aid = "a" + str(seq)
        while self.account(aid):
            seq += 1
            aid = "a" + str(seq)
        supplied = str(data.get("config_dir") or "").strip()
        folder = Path(supplied).expanduser() if supplied else self.path.parent / "agent-accounts" / aid
        if not folder.is_absolute():
            raise ValueError("Use an absolute path for the account's configuration directory.")
        folder = folder.resolve()
        if folder.exists() and not folder.is_dir():
            raise ValueError("The account's configuration path must be a directory.")
        if any(Path(a["config_dir"]).resolve() == folder for a in self.accounts()):
            raise ValueError("That directory already belongs to another account.")
        current = {"id": aid, "kind": kind.id, "name": name, "config_dir": str(folder)}
        self.data["account_seq"] = seq
        self.data.setdefault("agent_accounts", []).append(current)
        return current

    def remove_account(self, aid: str) -> None:
        # Never delete its directory or log it out: other Claude sessions may still use it.
        self.data["agent_accounts"] = [a for a in self.accounts() if a["id"] != aid]

    def account_options(self, kind: str, aid: str) -> dict:
        account = self.account(aid)
        if account is None or account["kind"] != agent_kind(kind).id:
            raise ValueError("That account is no longer saved for this agent. Choose another account.")
        return {"account_id": account["id"], "account_name": account["name"], "account_dir": account["config_dir"]}

    # -- API endpoints: OpenAI-compatible servers for the built-in agent, each with its own address, model and key

    def endpoints(self) -> list[dict]:
        return [e for e in self.data.get("endpoints") or [] if isinstance(e, dict) and e.get("id")]

    def endpoint(self, eid: str) -> dict | None:
        return next((e for e in self.endpoints() if e["id"] == eid), None)

    def save_endpoint(self, data: dict) -> dict:
        """Add an endpoint (no id) or change one. A key is only replaced by a new one typed in (the masked one the
        GUI shows comes back unchanged)."""
        numbers = {}
        for k in ("context_tokens", "max_sessions"):  # the model's context in tokens (empty = find out); a box's limit
            if k in data:
                try:
                    numbers[k] = int(str(data[k] or "").strip() or 0)
                except ValueError:
                    raise ValueError("the context size is a number of tokens, like 16384" if k == "context_tokens"
                                     else "the session limit is a number, like 1") from None
        current = self.endpoint(str(data.get("id") or ""))
        provider = str(data.get("provider") or (current or {}).get("provider") or "custom")
        preset = API_PRESETS.get(provider, {})
        for k in ("base_url", "model"):  # "Add" on an empty form added an endpoint that failed only when started
            if k == "model" and provider == "openai":
                continue
            if k in data and not str(data[k] or "").strip() and not preset.get(k):
                raise ValueError("Give the endpoint's API address and model, like https://api.deepseek.com/v1 and "
                                 "deepseek-chat.")
        if current is None:  # ids are never reused: a session resumed later can't end up on another machine
            ids = {e["id"] for e in self.endpoints()}
            n = max(int(self.data.get("endpoint_seq") or 0), len(ids)) + 1
            while f"e{n}" in ids:
                n += 1
            self.data["endpoint_seq"] = n
            current = {"id": f"e{n}"}
            self.data.setdefault("endpoints", []).append(current)
        for k in ("name", "provider", "base_url", "model"):
            if k in data:
                current[k] = str(data[k] or "").strip()
        for k, n in numbers.items():
            if n:
                current[k] = max(MIN_CONTEXT_TOKENS, n) if k == "context_tokens" else max(1, min(n, MAX_SESSIONS))
            else:
                current.pop(k, None)
        if data.get("api_key") and "•" not in str(data["api_key"]):
            current["api_key"] = str(data["api_key"]).strip()
        if data.get("clear_key"):
            current.pop("api_key", None)
        current.update(endpoint_entry(current))
        return current

    def remove_endpoint(self, eid: str) -> None:
        self.data["endpoints"] = [e for e in self.endpoints() if e["id"] != eid]

    @property
    def auto_compiler(self) -> bool:
        return bool(self.data.get("auto_compiler", True))

    def public(self) -> dict:
        def masked(e: dict) -> dict:
            out = {k: v for k, v in e.items() if k != "api_key"}
            if e.get("api_key"):
                out["api_key"], out["has_key"] = "•" * 8 + e["api_key"][-4:], True
            return out

        eps = [masked(e) for e in self.endpoints()]
        from .engine import autopilot as autopilot_engine
        return {"agent_accounts": [a | {"signin": agent_kind(a["kind"]).account_signin(a["config_dir"])}
                                    for a in self.accounts()], "endpoints": eps, "api": eps[0] if eps else {},
                "per_session": self.data.get("per_session", PER_SESSION), "last_project": self.data.get("last_project"),
                "autopilot_projects": autopilot_engine.running_limit(self.data.get("autopilot_projects",
                                                                                   autopilot_engine.MAX_RUNNING)),
                "autopilot_projects_limit": autopilot_engine.PROJECTS_LIMIT,
                "agent_local_enabled":bool(self.data.get('agent_local_enabled',True)),
                "agent_local_trials":self.data.get('agent_local_trials',3),
                "agent_local_seconds":self.data.get('agent_local_seconds',5),
                "reuse_auto": self.data.get("reuse_auto", True), "reuse_seconds": self.data.get("reuse_seconds", 120),
                "reuse_attempts": self.data.get("reuse_attempts", 128),
                "permuter_max_insns": self.data.get("permuter_max_insns", 400),
                "permuter_seconds": self.data.get("permuter_seconds", 60),
                "permuter_max_turns": self.data.get("permuter_max_turns", 4),
                "maintenance_cpu_percent": self.data.get("maintenance_cpu_percent", 0),
                "saved_recheck_minutes": self.data.get("saved_recheck_minutes", RECHECK_MINUTES),
                "saved_match_rechecks_paused": self.data.get("saved_match_rechecks_paused", False),
                "background_permuter_paused": self.data.get("background_permuter_paused", False),
                "worker_threads": self.data.get("worker_threads", 0), "worker_threads_default": workers.default_workers(),
                "iterative_enabled": self.data.get("iterative_enabled", False),
                "iterative_seconds": self.data.get("iterative_seconds", 120),
                "iterative_attempts": self.data.get("iterative_attempts", 128),
                "iterative_threads": self.data.get("iterative_threads", 0),
                "autopilot": self.data.get("autopilot", True), "budget_usd": self.data.get("budget_usd") or 0,
                "compiler_ramdisk": bool(self.data.get("compiler_ramdisk")),
                "compiler_ramdisk_path": getattr(self, "compiler_ramdisk_path", ""),
                "compiler_ramdisk_error": getattr(self, "compiler_ramdisk_error", ""),
                "auto_update": bool(self.data.get("auto_update")),
                "auto_restart_on_code_change": bool(self.data.get("auto_restart_on_code_change")), "check_updates": self.data.get("check_updates", True) is not False,
                "auto_compiler": self.auto_compiler,
                "rom_library": str(self.data.get("rom_library") or ""),
                "bridges_removed_seen": bool(self.data.get("bridges_removed_seen")),
                "launcher": _launcher(self.data.get("launcher") or {}), "recent_models": self.data.get("recent_models") or {}}


def session_options(entry: dict) -> dict:
    """What a built-in agent session needs from its endpoint."""
    out = {"endpoint": entry.get("id") or "", "provider": entry["provider"], "base_url": entry["base_url"],
           "model": entry["model"], "provider_name": entry["name"]}
    return out | {k: entry[k] for k in ("api_key", "context_tokens") if entry.get(k)}


def spread_sessions(settings: Settings, manager, picked: list[str], count: int, given: dict) -> list[tuple[dict, int]]:
    """(endpoint, sessions) for a start of `count` built-in agent sessions: spread over the endpoints picked, one
    at a time in turn, each up to its own limit of sessions at once (a small box serves one request at a time).
    A start without endpoints (an older GUI, or an address typed in) uses the first saved one, with what it
    changes; a saved key only ever goes to its own endpoint's address."""
    if not picked:
        first = settings.endpoints()[0] if settings.endpoints() else {}
        typed = {k: v for k, v in given.items() if k in ("provider", "base_url", "model", "context_tokens") and v}
        entry = endpoint_entry(first | typed)
        if first and entry["base_url"].rstrip("/") != first["base_url"].rstrip("/"):
            entry.pop("api_key", None)
        if not entry.get("base_url"):
            raise ValueError("add an API endpoint first (Agents & models): its address and model")
        if not entry["model"]:
            raise ValueError("Choose an API model before starting an agent.")
        return [(entry, count)]
    eps = [settings.endpoint(e) for e in picked]
    if any(e is None for e in eps):
        raise ValueError("an endpoint you picked isn't saved any more: pick again")
    if not str(given.get("model") or "").strip() and any(not e["model"] for e in eps):
        raise ValueError("Choose an API model before starting an agent.")
    busy = {e["id"]: sum(1 for x in manager.sessions.values() if x.options.get("endpoint") == e["id"]
                         and x.state in ("starting", "working", "waiting") and not x.stop.is_set()) for e in eps}
    plan = {e["id"]: 0 for e in eps}
    for _ in range(count):
        room = [e for e in eps if not e.get("max_sessions") or busy[e["id"]] + plan[e["id"]] < int(e["max_sessions"])]
        if not room:
            break
        pick = min(room, key=lambda e: (busy[e["id"]] + plan[e["id"]], eps.index(e)))
        plan[pick["id"]] += 1
    if not any(plan.values()):
        raise ValueError("every endpoint you picked already runs as many sessions as you allowed it")
    return [(e, plan[e["id"]]) for e in eps if plan[e["id"]]]


def _launcher(saved: dict) -> dict:
    """The last launcher choice; one saved for Gemini CLI (retired) comes back as Antigravity with its default model."""
    if saved.get("kind") and kind_id(saved["kind"]) != saved["kind"]:
        return {**saved, "kind": kind_id(saved["kind"]), "model": ""}
    return saved


def static_file(name: str) -> bytes | None:
    if ".." in name or name.startswith(("/", "\\")):
        return None
    try:
        return resources.files("decompnet.app").joinpath("static", name).read_bytes()
    except (FileNotFoundError, IsADirectoryError, OSError):
        return None
