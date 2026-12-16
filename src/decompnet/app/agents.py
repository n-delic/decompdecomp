"""Helper agents: the AI agents decompdecomp starts on a project. Only these work on projects; nobody connects from
outside.

This file is what's the same for every agent. What one agent does its own way (its command line, reading what it
prints, its models, the API helper's loop) is in its module in agents/, reached through the connector,
`agents.get(kind)`: a check of an agent's name here is a bug. Programs (Claude Code, Codex, Antigravity CLI, opencode)
run headless in a private working folder, each connected to this app's MCP endpoint on 127.0.0.1 with a token of its
own and allowed to use only its tools (_run_cli). An agent built into the app runs its own loop (Agent.run).

Every helper is a record in the database (`helpers`): what it is (kind, model, its name), what it does now (working,
waiting for something and until when, stopped and by whom, paused on an error it can't get past), what it said last,
how often it started again and what it spent. Each session it runs is a row of `helper_sessions` (spend, tokens,
turns, tool calls, compiles and matches, per model), so models can be compared on cost. The records outlive the app:
after a restart a dead helper's claim showed as a "connected agent" with no stop button, and its name was taken, so
numbers kept climbing (opencode-20). Now a helper from before shows as it was, its claim is released at start, and it
carries on if the app stopped it by quitting.

A helper starts again by itself after a session ends or fails, with a growing pause between failures; on a usage limit
it waits until the limit resets (when the agent says when) and carries on. Five fast failures in a row pause it, with
the error to read. Quitting the app ends every helper's whole process group (Manager.shutdown).

The prompt goes in on stdin, never on the command line: no length limit, and nothing in it is parsed.
"""

from __future__ import annotations

import asyncio
import collections
import json
import logging
import os
import re
import shutil
import signal
import sqlite3
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

from decompnet.hostenv import NO_WINDOW

from .. import agents, consoles, network, thread_status
from ..network import NetworkError
from ..read_cache import ReadPending
from . import agent_startup, tools
from .engine import RomNetwork

start_progress = ContextVar('agent-start-progress', default=None)


def report_start(message):
    if (report := start_progress.get()) is not None:
        report(message)


log = logging.getLogger("decompdecomp")
_windows_jobs: dict[int, object] = {}
_jobs_lock = threading.Lock()
_spend_lock = threading.Lock()
METADATA_WAIT = ('Waiting for project metadata before the next model request.',
                 'This helper retries automatically when local metadata is ready.')


def _close_windows_job(pid: int) -> bool:
    with _jobs_lock:
        job = _windows_jobs.pop(pid, None)
    if job is not None:
        job.close()
        return True
    return False


class Fatal(RuntimeError):
    """A helper can't work until the user changes something: it pauses with this, instead of trying again."""


class StartupMetadataPending(RuntimeError):
    """Local derived metadata is in flight; no model process has been launched."""


class ToolConnectionUnavailable(RuntimeError):
    """A recoverable tool connection failure; a CLI handshake retry may require a model request."""


def connection_failure(error, token):
    """Exception groups often hide the transport error; retain bounded, redacted leaf diagnostics."""
    children = getattr(error, 'exceptions', None)
    if children:
        return '; '.join(connection_failure(child, token) for child in children[:4])[:600]
    return (type(error).__name__+': '+(str(error) or 'no additional message')).replace(token, '[redacted]')[:600]


def resumable(s):
    return (s.state == 'stopped' and s.stopped_by == BY_QUIT or
            s.state == 'paused' and s.why.startswith("The app's tool connection is unavailable."))


# An agent's error that's about signing in or keys: then the pause says how to sign in
_SIGNIN = re.compile(r"auth|log ?in|sign(ed)? ?in|credential|api.?key|unauthori[sz]ed|\b401\b|\b403\b", re.I)

# Claims per helper session. Each session starts with a small, clean context (a function's assembly, drafts and
# diffs would otherwise ride along into the next one), but pays for its system prompt, tools and guides again:
# with 2 per session that was most of what small functions cost.
PER_SESSION = 8
# Tasks that are not matching functions: polishing, boundary reviews, asset discovery, the game's data as C
NOT_MATCHING = frozenset({"readable", "boundary", "assets", "data", "port", "boot", "globals", "playthrough", "filing"})
STARTUP_FACTS_CHARS = 1800
STARTUP_BRIEF_CHARS = 6000
MAX_AT_ONCE = 8  # helpers started with one click
MAX_PER_START = 24  # helpers one start may begin in total, across the models it picks: without it, many models at once
                    # would launch hundreds (a start used to check only each endpoint's own max_sessions)
FEED_LINES = 400  # what each helper said and did, kept for its details
FEED_TEXT = 4000  # characters of one feed line
LAST_WORDS = 600  # characters of the agent's last message kept on its record

# The states a helper is in. `stopped_by` says who stopped one: the user, the app quitting (it carries on when the
# app starts again), or the helper itself (nothing left, the budget spent).
LIVE = ("starting", "working", "waiting")
BY_YOU, BY_QUIT, BY_ITSELF = "you", "quit", "itself"

# Starting again. After a good session the next one starts at once; after a failure the pause doubles from
# BACKOFF_FIRST up to BACKOFF_LONGEST. FAST_FAILURES_TO_PAUSE failures in a row, each within FAST_FAILURE of its start,
# pause the helper: it can't work, and trying on only spends.
SESSION_GAP = 3
BACKOFF_FIRST = 10
BACKOFF_LONGEST = 10 * 60
FAST_FAILURE = 2 * 60
FAST_FAILURES_TO_PAUSE = 5
# the provider's limit of requests at once (HTTP 429): not the helper's failure, so waited out, this many times
THROTTLE_WAIT = 60
RUNNER_WAIT = 120  # polishing with its compiler unable to start: look again in two minutes
THROTTLES_IN_A_ROW = 10
# A plan's usage limit resets by itself: wait until the time the agent says, a little after it; when it says none,
# from LIMIT_WAIT_FIRST doubling up to LIMIT_WAIT_LONGEST. A reset further away than LIMIT_RESET_FURTHEST is misread.
LIMIT_WAIT_FIRST = 15 * 60
LIMIT_WAIT_LONGEST = 60 * 60
LIMIT_RESET_MARGIN = 60
LIMIT_RESET_FURTHEST = 8 * 24 * 3600
# in a room whose host is away: look again this often; the host counts as away after ROOM_STALE without an answer
ROOM_RETRY = 10
ROOM_STALE = 30
PREP_WAIT = 15 * 60  # longest wait for start_files before the helpers start anyway
ORDER_WAIT = 2  # Give fresh twin priorities a head start, then use the current claim queue.
ORDER_POLL = 0.1  # Stop responds while ordering is still in progress.
STOP_GRACE = 5  # seconds between asking a helper's processes to end (SIGTERM) and ending them (SIGKILL)

# Every process a helper starts carries this in its environment, set to the app's home: quitting ends them, even one
# that left the helper's process group (opencode 2 starts a background `opencode serve --service`, which outlived
# its parent as a child of PID 1), and a start after a crash ends what the crashed app left. The home tells a
# development copy's helpers from the release's.
HELPER_ENV = "DECOMP_HELPER_OF"
# /proc/<pid>/stat after the command's closing parenthesis: field 22 (starttime) is the 20th, counted from 0 at 19
STAT_STARTTIME_INDEX = 19
PROCFS = Path("/proc")

# finding which agents are installed: DECOMP_DETECT_AGENTS=off never runs one (the tests set it: `agy models` starts
# the MCP servers in Antigravity's settings)
DETECT_ENV = "DECOMP_DETECT_AGENTS"
SCHEMA = (
    """CREATE TABLE IF NOT EXISTS helpers(
      id INTEGER PRIMARY KEY, project TEXT NOT NULL, kind TEXT NOT NULL, model TEXT NOT NULL DEFAULT '',
      name TEXT NOT NULL, label TEXT NOT NULL, options TEXT NOT NULL DEFAULT '{}', state TEXT NOT NULL,
      why TEXT NOT NULL DEFAULT '', todo TEXT NOT NULL DEFAULT '', until REAL, stopped_by TEXT NOT NULL DEFAULT '',
      last_message TEXT NOT NULL DEFAULT '', started_at REAL, restarts INTEGER NOT NULL DEFAULT 0,
      sessions INTEGER NOT NULL DEFAULT 0, usd REAL NOT NULL DEFAULT 0, tokens INTEGER NOT NULL DEFAULT 0,
      pid INTEGER, pid_start INTEGER, UNIQUE(project, name))""",
    """CREATE TABLE IF NOT EXISTS helper_sessions(
      id INTEGER PRIMARY KEY, helper_id INTEGER NOT NULL, project TEXT NOT NULL, kind TEXT NOT NULL,
      model TEXT NOT NULL, agent TEXT NOT NULL, started_at REAL NOT NULL, ended_at REAL,
      outcome TEXT NOT NULL DEFAULT '', usd REAL NOT NULL DEFAULT 0, input_tokens INTEGER NOT NULL DEFAULT 0,
      output_tokens INTEGER NOT NULL DEFAULT 0, cache_read_tokens INTEGER NOT NULL DEFAULT 0,
      cache_write_tokens INTEGER NOT NULL DEFAULT 0, tokens INTEGER NOT NULL DEFAULT 0,
      turns INTEGER NOT NULL DEFAULT 0, tool_calls INTEGER NOT NULL DEFAULT 0, compiles INTEGER NOT NULL DEFAULT 0,
      matches INTEGER NOT NULL DEFAULT 0, task TEXT NOT NULL DEFAULT '')""",
    "CREATE INDEX IF NOT EXISTS idx_helper_sessions_handoff ON helper_sessions(helper_id,project,id)",
    "CREATE INDEX IF NOT EXISTS idx_helper_sessions_model ON helper_sessions(project, model)",
    "CREATE INDEX IF NOT EXISTS idx_helper_sessions_worker ON helper_sessions(helper_id,agent,ended_at)",
    """CREATE TABLE IF NOT EXISTS helper_user_messages(
      id INTEGER PRIMARY KEY AUTOINCREMENT, helper_id TEXT NOT NULL, project TEXT NOT NULL,
      created_at REAL NOT NULL, text TEXT NOT NULL, delivered_at REAL)""",
    "CREATE INDEX IF NOT EXISTS idx_helper_user_messages_pending ON helper_user_messages(helper_id, project, delivered_at, id)",
)
TOKEN_KINDS = ("input", "output", "cache_read", "cache_write")  # what agents report, as `usage` items say it
# A model spinning on a project: in the last SPIN_WINDOW its helpers compiled at least SPIN_COMPILES times, and either
# matched once per SPIN_ALONE compiles or worse, or needed SPIN_RATIO times the compiles a match of another model at
# work there (one with SPIN_MATCHES matches or more). On an Xbox game in one night: one model's 462 sessions
# compiled 5,741 times for 10 matches ($138), another's 22 compiled 1,184 times for 26 ($199).
SPIN_WINDOW = 24 * 3600
SPIN_COMPILES = 200
SPIN_ALONE = 200
SPIN_RATIO = 4
SPIN_MATCHES = 3


# what an agent CLI says when nobody signed in to it (Claude Code: "Not logged in · Please run /login"; Oh My Pi:
# "No default model selected. Use /login, ..." on stderr, and a failed request's "401 Incorrect API key provided: ..."
# as the errorMessage of a stdout message_end, so the words are matched wherever a CLI says them)
_SIGNED_OUT = re.compile(r"not logged in|run /login|use /login|run ['\"]?(?:agent|kimi) login|no model configured|"
                         r"no api key found|incorrect api key|"
                         r"authentication required|invalid api key|not authenticated|please (?:log|sign) ?in|"
                         r"auth(?:entication)? (?:method|required)", re.I)
# and when its sign-in stopped working (Claude Code, exit code 1 at once, nothing done: "Failed to authenticate: OAuth
# session expired and could not be refreshed", its message marked "error": "authentication_failed"). Read as a plain
# failure, it went by unnoticed in a long session: two helpers retried after 10, 19, 39 and 76 s with no state saying
# why, until the user happened to sign in again. It may be passing (a refresh that failed once), so it's tried a few
# more times, then the helper asks for a new sign-in.
AUTH_FAILED = re.compile(r"failed to authenticate|oauth (?:session|token)[^.\n]{0,40}(?:expired|revoked|invalid)|"
                         r"authentication_(?:failed|error)|could not be refreshed|\b401\b[^\n]{0,80}unauthori[sz]ed|"
                         r"token (?:has )?expired|authorization grant[^.\n]{0,40}(?:invalid|revoked|expired)|\binvalid_grant\b", re.I)
AUTH_RETRIES = 3  # failed sign-ins in a row before the helper pauses and asks for a new one
AUTH_WAIT = 60  # seconds before the first try again, doubling
# what a model's provider says when the account has no credit left (DeepSeek: "Insufficient Balance", OpenAI:
# "insufficient_quota", Anthropic: "credit balance is too low", OpenCode: "quota exceeded"): trying again can't help
# until it's topped up
_NO_CREDIT = re.compile(r"insufficient[ _](?:balance|credits?|funds|quota)|exceeded your current quota|"
                        r"credit balance is too low|payment required|out of credits?|requires usage credits", re.I)
# and when it's asked too much at once (HTTP 429): it works again in a while
THROTTLED = re.compile(r"too many requests|rate[ _-]?limit|concurrency[ _-]?limit|\b429\b|overloaded", re.I)
# A remote model-capacity refusal is not a failed local MCP handshake.
PROVIDER_CAPACITY = re.compile(r"\bUNAVAILABLE\s*\(\s*code\s+503\b|\bno capacity available for model\b|"
                               r"\bUpstream request failed: Model is unavailable\b", re.I)
# and when a subscription's allowance is used up for now (Claude Code: "usage limit reached", "You've hit your
# session limit", Codex: "You've hit your usage limit", Antigravity: RESOURCE_EXHAUSTED, OpenCode Go: "quota
# exceeded"): it resets by itself in hours, so a helper waits for it instead of stopping (a night's run lost most of
# its helpers that way; Claude Code's "session limit" wording once paused them as five fast failures)
LIMIT = re.compile(r"(?:usage|session|weekly) limit|(?<!rate )(?<!rate-)(?<!rate_)(?<!concurrency )"
                    r"(?<!concurrency-)(?<!concurrency_)limit (?:reached|exceeded)|"
                    r"hit your (?:(?!rate\b)[\w-]+ )?limit|quota[ _](?:exceeded|exhausted)|resource[ _]exhausted|"
                    r"out of (?:usage|messages)", re.I)
# OpenCode Zen's free models are refused once the free allowance is used up, while the same account's
# OpenCode Go models keep working. It is a model decision, not the account's subscription limit: one
# N64 game's Go helpers all waited out an "account" cooldown because a free helper was refused, and
# each free retry re-armed it. Both the provider's wording and agents.FREE_ALLOWANCE must be kept out
# of the account-limit classifier, including the title-request lines opencode logs on stderr.
FREE_MODEL_ALLOWANCE = re.compile(r'Free usage limit reached|' + re.escape(agents.FREE_ALLOWANCE), re.I)
# When a limit resets, as agents say it. Claude Code: "usage limit reached|1792140000" (seconds since 1970), or
# "5-hour limit reached ∙ resets 3pm (Europe/Berlin)"; Codex: "try again in 2 hours 13 minutes" or "try again at
# 8:05 PM"; Gemini: "Please retry in 46.6s"; others an ISO time after "reset" or "until".
_RESET_EPOCH = re.compile(r"limit reached\|(\d{9,11})\b", re.I)
_RESET_IN = re.compile(r"(?:try again|retry|resets?|available again)\s+in\s+((?:\d+(?:\.\d+)?\s*[a-z]+[\s,]*(?:and\s+)?)+)",
                       re.I)
_DURATION_PART = re.compile(r"(\d+(?:\.\d+)?)\s*([dhms])", re.I)
_SECONDS = {"d": 86400, "h": 3600, "m": 60, "s": 1}
_RESET_AT = re.compile(r"(?:resets?|try again|available again)(?:\s+at)?\s+(\d{1,2})(?::(\d{2}))?\s*([ap])?\.?m?\b\.?"
                       r"(?:\s*\(([A-Za-z_]+(?:/[A-Za-z_+-]+)+|UTC)\))?", re.I)
_RESET_DATE = re.compile(
    r"(?:resets?|try again|available again)(?:\s+at)?\s+"
    r"(Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|"
    r"Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\s+(\d{1,2})"
    r"(?:,?\s+(\d{4}))?\s+(?:at\s+)?(\d{1,2})(?::(\d{2}))?\s*([ap])?\.?m?\b\.?"
    r"(?:\s*\(([^()\r\n]*)\))?", re.I)
_RESET_ISO = re.compile(r"(?:reset|again|until|after)\D{0,40}?(\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(?::\d{2})?(?:\.\d+)?"
                        r"(?:Z|[+-]\d{2}:?\d{2})?)", re.I)
HOURS_HALF_DAY = 12


def no_credit(said: str) -> str | None:
    """The helper's error when its model's provider says the account is out of credit, else None."""
    if not (m := _NO_CREDIT.search(said)):
        return None
    return (f"the model's provider says the account is out of credit (“{m.group(0)}”): top it up or select another available model, then "
            "start the agents again")


def _dated_reset(match, now):
    """English month/day reset messages, with no locale-dependent month parsing."""
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

    month = 'jan feb mar apr may jun jul aug sep oct nov dec'.split().index(match[1][:3].lower()) + 1
    hour, minute, half, zone = int(match[4]), int(match[5] or 0), match[6], match[7]
    if not match[5] and not half:
        return None  # A date followed by a bare number is not an unambiguous clock.
    if half:
        if not 1 <= hour <= 12:
            return None
        hour = hour % HOURS_HALF_DAY + (HOURS_HALF_DAY if half.lower() == 'p' else 0)
    try:
        tz = timezone.utc if zone and zone.upper() == 'UTC' else ZoneInfo(zone) if zone is not None else None
        year = int(match[3]) if match[3] else datetime.fromtimestamp(now, tz).year
        when = datetime(year, month, int(match[2]), hour, minute, tzinfo=tz)
        when = when if tz else when.astimezone()
        if not match[3] and when.timestamp() < now - LIMIT_RESET_MARGIN:
            when = datetime(year+1, month, int(match[2]), hour, minute, tzinfo=tz)
            when = when if tz else when.astimezone()
        return when.timestamp()
    except (ValueError, ZoneInfoNotFoundError):
        return None


def limit_reset(said: str, now: float | None = None) -> float | None:
    """When a usage limit resets (seconds since 1970), read from what the agent said; None when it doesn't say, or
    says something implausible."""
    now = time.time() if now is None else now
    at = None
    if (m := _RESET_EPOCH.search(said)):
        at = float(m.group(1))
    elif (m := _RESET_IN.search(said)):
        at = now + sum(float(n) * _SECONDS[unit.lower()] for n, unit in _DURATION_PART.findall(m.group(1)))
    elif (m := _RESET_ISO.search(said)):
        try:
            when = datetime.fromisoformat(m.group(1).replace(" ", "T"))
            at = (when if when.tzinfo else when.astimezone()).timestamp()
        except ValueError:
            at = None
    elif (m := _RESET_DATE.search(said)):
        at = _dated_reset(m, now)
    elif (m := _RESET_AT.search(said)) and (m.group(2) or m.group(3)):  # "resets 3" alone could be anything
        hour, minute, half, zone = int(m.group(1)), int(m.group(2) or 0), (m.group(3) or "").lower(), m.group(4)
        if half:
            hour = hour % HOURS_HALF_DAY + (HOURS_HALF_DAY if half == "p" else 0)
        tz = None
        if zone and zone.upper() == "UTC":
            tz = timezone.utc
        elif zone:
            from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

            try:
                tz = ZoneInfo(zone)
            except (ZoneInfoNotFoundError, ValueError):
                tz = None
        try:
            here = datetime.fromtimestamp(now, tz) if tz else datetime.fromtimestamp(now).astimezone()
            when = here.replace(hour=hour, minute=minute, second=0, microsecond=0)
        except ValueError:
            return None
        if when.timestamp() <= now:
            when += timedelta(days=1)
        at = when.timestamp()
    if at is None or not now - LIMIT_RESET_MARGIN < at < now + LIMIT_RESET_FURTHEST:
        return None
    return at


def helper_name(kind: str, model: str | None, taken: set[str]) -> str:
    """The agent identity of a helper: its kind and its model, numbered (opencode-deepseek-v4.1-flash-1). Matches,
    compiles and statistics hang off this name, so a model never inherits another's: helpers used to be opencode-1,
    opencode-2... whatever model they ran, and a re-added helper with another model took over the old one's record.
    The same model again gets the same name back and carries on its record."""
    m = re.sub(r"[^a-z0-9._-]+", "-", (model or "").lower().rsplit("/", 1)[-1]).strip("-._")
    m = m.removeprefix(f"{kind}-")[:24]  # claude-opus-4-6-1, not claude-claude-opus-4-6-1
    base = f"{kind}-{m}" if m else kind
    k = 1
    while f"{base}-{k}" in taken:
        k += 1
    return f"{base}-{k}"


def _which(cmd: str) -> str | None:
    found = shutil.which(cmd)
    if found:
        return found
    home = Path.home()
    directories = [home / ".local" / "bin", home / ".claude" / "local", home / ".opencode" / "bin",
                   home / ".npm-global" / "bin"]
    if os.name != "nt":
        # Desktop launchers do not inherit nvm's shell initialization. nvm-windows uses a different layout.
        nvm = Path(os.environ.get("NVM_DIR", home / ".nvm")) / "versions" / "node"
        def version_key(folder):
            return tuple(int(part) for part in re.findall(r"\d+", folder.name))
        directories.extend(folder / "bin" for folder in sorted(nvm.glob("v*"), key=version_key, reverse=True))
    if os.name == "nt":
        directories.append(Path(os.environ.get("APPDATA", home / "AppData" / "Roaming")) / "npm")
        directories.append(Path(os.environ.get("LOCALAPPDATA", home / "AppData" / "Local")) / "agy" / "bin")
    for d in directories:
        if os.name == "nt":
            found = shutil.which(cmd, path=str(d))
            if found:
                return found
        elif (d / cmd).is_file() and os.access(d / cmd, os.X_OK):
            return str(d / cmd)
    # a copy inside an app bundle the agent names (WorkBuddy.app's own codebuddy)
    for place in (p for a in agents.AGENTS if a.command == cmd for p in a.places):
        p = Path(place).expanduser()
        if p.is_file() and os.access(p, os.X_OK):
            return str(p)
    return None


def detect(quick: bool = False) -> list[dict]:
    """Which agents are installed, their versions and models. `quick` (or DECOMP_DETECT_AGENTS=off) runs none of
    them, only looks where they are: running them takes seconds (`agy models` alone about three, and it starts the MCP
    servers in Antigravity's settings), so the app does that in the background (Manager.detected)."""
    quick = quick or os.environ.get(DETECT_ENV) == "off"
    out = []
    for k in agents.AGENTS:
        row = k.describe()
        if not k.command:
            row.update(installed=True, version=None, path=None)
        else:
            path = _which(k.command)
            row.update(installed=path is not None, path=path, version=None)
            if path:
                row.update(version=k.version(path, run=not quick), models=k.models(path, run=not quick),
                           default_model=k.config_model())
        if row["install"].startswith("npm ") and not row["installed"] and not shutil.which("npm"):
            row["needs"] = "Node.js (https://nodejs.org) for npm"
        out.append(row)
    return out


# ---------------------------------------------------------------------------------- sessions

def _stdin_payload(prompt: str | None) -> str | None:
    """What to write to a helper's stdin. None means its prompt went in a file (zcode's --attach), so write no
    prompt text and just close the pipe. On Windows, winhelper.py still needs its \x01 gate before it starts the
    CLI; that gate is app plumbing, not prompt text, and must arrive even for an empty (or file) prompt."""
    gate = "\x01" if os.name == "nt" else ""
    if prompt is None:
        return gate or None
    return gate + prompt


def _feed_stdin(proc: subprocess.Popen, prompt: str | None) -> None:
    """Write `_stdin_payload(prompt)` and close the pipe, so the agent sees end of input."""
    payload = _stdin_payload(prompt)
    if payload is not None:
        proc.stdin.write(payload)
    proc.stdin.close()


def _fresh_usage() -> dict:
    return {"usd": 0.0, "tokens": 0, "turns": 0, "tool_calls": 0, "coverage": "unknown"} | {k: 0 for k in TOKEN_KINDS}


@dataclass
class Session:
    """A helper: its record (the `helpers` row, id as text) and, while it runs, its thread, process and feed."""
    id: str
    kind: str
    label: str
    slug: str
    agent_name: str
    options: dict
    state: str = "starting"  # starting | working | waiting | stopped | paused
    why: str = ""  # the state in words: waiting for what, stopped why, paused on what error
    todo: str = ""  # paused: what the user can do about it
    until: float | None = None  # waiting: until when
    stopped_by: str = ""  # BY_YOU | BY_QUIT | BY_ITSELF
    last_message: str = ""  # the agent's own last words
    started_at: float = field(default_factory=time.time)
    restarts: int = 0  # started again by itself, after a failure or a usage limit
    runs: int = 0  # sessions
    configuration_error: bool = False
    error: str = ""  # the last error
    feed: collections.deque = field(default_factory=lambda: collections.deque(maxlen=FEED_LINES))
    seq: int = 0
    record: Callable[[str, object], None] | None = field(default=None, repr=False)  # current session transcript callback
    session_id: int = 0
    prompt_config: dict | None = field(default=None, repr=False)
    startup_context: str | None = field(default=None, repr=False)
    startup_stage: str = ""
    startup_stage_at: float | None = None
    tool_handshake_failures: int = 0
    tool_handshake_required: bool = False
    context_budget: object | None = field(default=None, repr=False)
    rotated: bool = False
    stop: threading.Event = field(default_factory=threading.Event)
    thread: threading.Thread | None = None
    proc: subprocess.Popen | None = None
    pid_start: int | None = None
    usd: float = 0.0  # what the agent's provider charged, as the agent reports it
    tokens: int = 0
    usage: dict = field(default_factory=_fresh_usage)  # this session's counts (helper_sessions)
    signed_out: bool = False  # the agent CLI isn't signed in: trying again won't help
    auth_failed: bool = False  # its sign-in failed (an expired session): tried a few times, then a new sign-in
    throttled: bool = False  # the last run ended on the provider's limit of requests at once: not a failure
    limited: bool = False  # the last run ended on the plan's usage limit: wait for it to reset
    cooldown_observed: float = 0
    provider_waiting: bool = False
    provider_retry_requested: bool = False
    output_limit_retries: int = 0
    continuation_attempts: int = 0
    continuation_note: str = ""
    limit_until: float | None = None  # when the agent said that limit resets

    @property
    def model(self) -> str:
        return str(self.options.get("model") or "")

    def push(self, kind: str, text: str) -> None:
        prior = self.feed[-1] if self.feed else None
        if kind == 'info' and prior and prior['type'] == kind and prior['text'] == text:
            return  # Avoid repeating the same status in the feed, transcript and file log.
        if self.record and kind in ("text", "think", "error", "info", "termination", "user_message"):
            self.record(kind, text)
        self.seq += 1
        self.feed.append({"seq": self.seq, "t": time.time(), "type": kind, "text": text[:FEED_TEXT]})
        if kind == "text":
            self.last_message = text[:LAST_WORDS]
        if kind in ("info", "error"):  # starts, waits, stops and errors outlive the session: why a night went as it did
            log.info("helper %s (%s): %s", self.agent_name, self.slug, text[:500])

    def limit_alternative(self, kind) -> dict | None:
        """The same model on another of the user's accounts, while this helper is held by its allowance (a free model
        out of its limit): the card offers it as one button (Agent.limit_alternative)."""
        if self.state not in ("paused", "waiting") or not self.model or self.options.get("model_replacement"):
            return None
        try:
            return kind.limit_alternative(self.model, " ".join(str(part or "") for part in (self.why, self.error, self.todo)),
                                          kind.cached_models())
        except Exception:
            return None

    def snapshot(self, since: int = 0) -> dict:
        kind = agents.get(self.kind)
        return {"id": self.id, "kind": self.kind, "kind_name": kind.name, "can_login": kind.supports_login, "label": self.label,
                "account_id": self.options.get("account_id") or "", "account_name": self.options.get("account_name") or "",
                "account_label": kind.account_label(self.model),
                "selection": self.options.get("selection") or {},
                "boundary_function":self.options.get("boundary_function"), "boundary_until":self.options.get("boundary_until"),
                "focus_function":self.options.get("focus_function"), "focus_until":self.options.get("focus_until"),
                "focus_id":self.options.get("focus_id"), "focus_minutes":self.options.get("focus_minutes"),
                "focus_max_tries":self.options.get("focus_max_tries"),
                "focus_tries_used":self.options.get("focus_tries_used", 0),
                "per_session": self.options.get("per_session", PER_SESSION),
                "automatic_assignment": self.options.get("automatic_assignment", False),
                "focus_near_matches": self.options.get("focus_near_matches", False),
                "focus_converted": bool(self.options.get("focus_converted")),
                "task": self.options.get("task") or "",  # "readable": it polishes matched code
                "slug": self.slug, "agent": self.agent_name, "model": self.model, "state": self.state, "why": self.why,
                "provider_waiting": self.provider_waiting, "provider_retry_requested": self.provider_retry_requested,
                "configuration_error": self.configuration_error, "todo": self.todo, "until": self.until, "stopped_by": self.stopped_by,
                "last_message": self.last_message, "runs": self.runs, "restarts": self.restarts, "error": self.error,
                "startup_stage": self.startup_stage, "startup_stage_at": self.startup_stage_at,
                "started_at": self.started_at, "usd": round(self.usd, 4), "tokens": self.tokens,
                "current_usage_coverage": self.usage.get("coverage", "unknown"),
                "limit_alternative": self.limit_alternative(kind),
                # a copy first (one C call, which no other thread interrupts): the helper's own thread appends to the feed
                # while a page asks for it, and iterating the deque itself raised "deque mutated during iteration"
                "feed": [f for f in self.feed.copy() if f["seq"] > since]}


def spin_advice(recent: list[dict]) -> dict[tuple[str, str], str]:
    """A sentence for each model spinning on a project (SPIN_*), by (kind, model): what its helpers got for their
    compiles lately and what a stronger model might do, for the user to weigh, not an order. `recent`: costs' rows
    (kind, model, usd, compiles, matches) for the last SPIN_WINDOW."""
    def name(r):
        return r["model"] or r["kind"]

    def per_match(r):
        return (r["compiles"] or 0) / r["matches"] if r["matches"] else None

    def money(r):
        return f", ${r['usd'] / r['matches']:,.2f} a match" if r["usd"] and r["matches"] else ""

    proven = [r for r in recent if (r["matches"] or 0) >= SPIN_MATCHES]
    best = min(proven, key=per_match, default=None)
    out = {}
    for r in recent:
        compiles, matches = r["compiles"] or 0, r["matches"] or 0
        if compiles < SPIN_COMPILES or r is best:
            continue
        mine = compiles / matches if matches else float("inf")
        if best is not None and mine >= SPIN_RATIO * per_match(best):
            cheaper = bool(r["usd"] and best["usd"] and (not matches or r["usd"] / matches > best["usd"] / best["matches"]))
            out[(r["kind"], r["model"])] = (
                f"In the last day {name(r)}'s helpers here made {compiles:,} compiles for "
                f"{matches or 'no'} match{'es' * (matches != 1)}{money(r)}; {name(best)}'s needed about "
                f"{per_match(best):,.0f} compiles a match{money(best)}. What's left of this game may be past what "
                f"{name(r)} does well: {name(best)} could get further{', for less' if cheaper else ''}. You might "
                f"give {name(r)} fewer helpers here.")
        elif mine >= SPIN_ALONE:
            out[(r["kind"], r["model"])] = (
                f"In the last day {name(r)}'s helpers here made {compiles:,} compiles for "
                f"{matches or 'no'} match{'es' * (matches != 1)}{money(r)}. What's left of this game may be past what "
                f"{name(r)} does well: a stronger model could get further.")
    return out


def _proc_start(pid: int) -> int | None:
    """When a process started (clock ticks since boot): with its pid, it tells that process from a later one that
    got the same pid."""
    if sys.platform == "darwin":
        try:
            result = subprocess.run(["ps", "-p", str(pid), "-o", "lstart="], capture_output=True, text=True, timeout=5)
            if result.returncode == 0 and result.stdout.strip():
                from datetime import datetime

                return int(datetime.strptime(result.stdout.strip(), "%a %b %d %H:%M:%S %Y").timestamp())
        except (OSError, ValueError, subprocess.TimeoutExpired):
            pass
        return None
    try:
        return int(Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[STAT_STARTTIME_INDEX])
    except (OSError, ValueError, IndexError):
        return None


def _group_alive(pgid: int) -> bool:
    try:
        os.killpg(pgid, 0)
        return True
    except (ProcessLookupError, PermissionError):
        return False


def _end_groups(pgids: set[int], grace: float = STOP_GRACE) -> None:
    """End these process groups: asked first (SIGTERM), ended (SIGKILL) whatever is left after `grace` seconds."""
    if os.name == "nt":
        from ..winprocess import terminate_tree

        for pid in pgids:
            if pid > 1 and not _close_windows_job(pid):  # fallback for processes started without a job
                try:
                    terminate_tree(pid)
                except OSError:
                    log.warning("couldn't stop helper process tree %s", pid, exc_info=True)
        return
    pgids = {g for g in pgids if g > 1 and g != os.getpgid(0)}  # never the app's own group
    for g in pgids:
        try:
            os.killpg(g, signal.SIGTERM)
        except (ProcessLookupError, PermissionError):
            pass
    deadline = time.time() + grace
    while pgids and time.time() < deadline:
        pgids = {g for g in pgids if _group_alive(g)}
        time.sleep(0.1)
    for g in pgids:
        try:
            os.killpg(g, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass


def _terminate(proc: subprocess.Popen) -> None:
    """End a helper's agent with everything it started (node starts opencode, opencode its server...): its process
    group, asked to end now and ended for good STOP_GRACE seconds later, without waiting here."""
    def end():
        # Keep the process handle until cleanup ends: Windows must not reuse its pid for an unrelated program.
        if os.name == "nt" and proc.poll() is not None:
            _close_windows_job(proc.pid)
        else:
            _end_groups({proc.pid})
    threading.Thread(target=end, daemon=True, name=f"end-{proc.pid}").start()


def connection_retry_delay(failures, worker_id):
    """Fast initial recovery, then at most one reconnect per five minutes during a sustained outage."""
    return min(300, 5 * 2 ** min(max(0, failures-1), 6)) + (int(worker_id) % 31)


class Manager:
    def __init__(self, net: RomNetwork, home: Path, mcp_url: str):
        self.net, self.home, self.mcp_url = net, home, mcp_url
        from .transcripts import service
        self.transcripts = service(net)
        self.sessions: dict[str, Session] = {}
        self.assignments: dict[int, str] = {}  # agent id -> project slug
        self._lock = threading.RLock()
        self._model_change_lock = threading.Lock()
        self._pending_user_helpers: set[tuple[str, str]] = set()
        net.on_external_match = self.matched_elsewhere
        # Bound only short local connection probes, never the number of running agents.
        self._tool_startup_slots = threading.BoundedSemaphore(8)
        self._metrics_locks = {}
        self._prep: dict[str, threading.Event] = {}  # slug -> giving its code source files before agents claim
        self._found: list[dict] | None = None  # the agents installed, as last found (detected)
        self._finding: threading.Thread | None = None
        self._down = False
        self.on_stop = lambda: None  # set by the server: close tunnels when the app quits
        # set by the server: a helper's options as they are now (an API helper's key comes from its saved endpoint,
        # never from its record), or None when it can't carry on (its endpoint was removed)
        self.options_now = lambda kind, options: options
        with net.store.tx() as db:
            for statement in SCHEMA:
                db.execute(statement)
            if "usage_coverage" not in {r[1] for r in db.execute("PRAGMA table_info(helper_sessions)")}:
                db.execute("ALTER TABLE helper_sessions ADD COLUMN usage_coverage TEXT NOT NULL DEFAULT 'unknown'")
            if "task" not in {r[1] for r in db.execute("PRAGMA table_info(helper_sessions)")}:
                # Sessions from before it was kept take their helper's task now, while its record is there. Ids are
                # reused (helpers.id has no AUTOINCREMENT), so the helper must also be the session's project and
                # agent name: by id alone an old session took a new helper's task. A helper switched from polishing
                # to decompiling counts its polishing as decompiling until it ages out of SPIN_WINDOW. Its options
                # may not be JSON (an empty value, which _restore reads as no options): json_extract of one stopped
                # the app from starting, so json_valid guards it.
                db.execute("ALTER TABLE helper_sessions ADD COLUMN task TEXT NOT NULL DEFAULT ''")
                db.execute("UPDATE helper_sessions SET task=COALESCE((SELECT CASE WHEN json_valid(h.options) THEN "
                           "json_extract(h.options, '$.task') END FROM helpers h "
                           "WHERE h.id=helper_sessions.helper_id AND h.project=helper_sessions.project "
                           "AND h.name=helper_sessions.agent), '')")
            columns = {r[1] for r in db.execute("PRAGMA table_info(helper_sessions)")}
            for column in ("account_id", "account_name"):
                if column not in columns:
                    db.execute(f"ALTER TABLE helper_sessions ADD COLUMN {column} TEXT NOT NULL DEFAULT ''")
            from .session_history import prepare
            prepare(db)
        # End process accounting; supported CLIs can still resume their saved conversation.
        with net.store.tx() as db:
            db.execute("UPDATE helper_sessions SET ended_at=?, outcome='interrupted' WHERE ended_at IS NULL",
                       (time.time(),))
            for row in db.execute("SELECT DISTINCT project, helper_id FROM helper_user_messages WHERE delivered_at IS NULL"):
                self._pending_user_helpers.add((str(row[0]), str(row[1])))
        from .session_storage import prepare as session_store
        started = time.time()
        def interrupted(store, projects):
            try:  # a read first: most projects have no session left open, and need no writer
                if not store.one("SELECT 1 FROM helper_sessions WHERE ended_at IS NULL AND started_at<=? LIMIT 1", started):
                    return
            except sqlite3.OperationalError:
                pass  # no sessions table yet: prepare it below
            for pid in projects:session_store(net, pid)
            with store.tx() as db:
                db.execute("UPDATE helper_sessions SET ended_at=?,outcome='interrupted' WHERE ended_at IS NULL "
                           "AND started_at<=?", (time.time(), started))
        files = getattr(net, '_project_files', None)
        if files is not None:
            # Each project's sessions from before this start end when the project opens: opening all of a home's
            # projects here kept 302 of them open before the user had clicked one.
            files.on_open.append(lambda store: interrupted(store, [store.project_namespace]))
            with files.lock:already = list(files.opened.items())
            for pid, store in already:interrupted(store, [pid])
        else:
            for store, projects in net.project_stores():
                if store is not net.store:interrupted(store, projects)
        self._restore()
        self.refresh_detected()

    def budget(self) -> float:
        return 0.0  # set by the server from the settings

    # -- the records

    def _restore(self) -> None:
        """The helpers from before the app started, as they were. One that was working when the app closed (it quit,
        or crashed) is stopped, with what it left running ended, and carries on in resume(). Every helper's claim is
        released now: its process is gone, and the function waited for the claim to expire meanwhile."""
        crashed: set[int] = set()
        for r in self.net.store.all("SELECT * FROM helpers ORDER BY id"):
            options = json.loads(r["options"] or "{}")
            s = Session(str(r["id"]), r["kind"], r["label"], r["project"], r["name"], options, state=r["state"],
                        why=r["why"], todo=r["todo"], until=r["until"], stopped_by=r["stopped_by"],
                        last_message=r["last_message"], started_at=r["started_at"] or time.time(),
                        restarts=r["restarts"], runs=r["sessions"], usd=r["usd"], tokens=r["tokens"])
            if s.kind not in {a.id for a in agents.AGENTS}:
                continue
            if s.state in LIVE:
                from .session_recovery import checkpoint
                checkpoint(self.net, s)
                if r["pid"] and r["pid_start"] is not None and _proc_start(r["pid"]) == r["pid_start"]:
                    crashed.add(r["pid"])
                s.state, s.stopped_by, s.until = "stopped", BY_QUIT, None
                s.why = "decompdecomp closed while it worked"
                self._save(s)
            self.sessions[s.id] = s
        _end_groups(crashed | self._strays())
        # helpers, and the runners from before records (named like helpers): with a note on each function, and a
        # 'stopped' event that ends their run (what they released in it no longer keeps them off it)
        self.net.release_local_claims()

    def _save(self, s: Session, *, db=None) -> None:
        if self._down and db is None:return  # shutdown owns the single batched recovery write
        pid = s.proc.pid if s.proc is not None and s.proc.poll() is None else None
        def write(db):
            db.execute("UPDATE helpers SET label=?, state=?, why=?, todo=?, until=?, stopped_by=?, last_message=?, "
                       "started_at=?, restarts=?, sessions=?, usd=?, tokens=?, pid=?, pid_start=?, options=? WHERE id=?",
                       (s.label, s.state, s.why, s.todo, s.until, s.stopped_by, s.last_message, s.started_at,
                        s.restarts, s.runs, s.usd, s.tokens, pid, s.pid_start if pid else None,
                        json.dumps({k:v for k,v in s.options.items() if k != "api_key"}), s.id))
        if db is not None:write(db)
        else:
            with self.net.store.tx() as connection:write(connection)

    def _record(self, slug: str, kind: str, name: str, label: str, options: dict) -> Session:
        """The helper `name` on this project: its record from before (it carries on its numbers), or a new one."""
        kept = {k: v for k, v in options.items() if k != "api_key"}  # the key stays in the settings
        s = next((x for x in self.sessions.values() if x.slug == slug and x.agent_name == name), None)
        if s is not None:
            # a restart keeps the helper's own prompts and tool choices (this fork keeps those in its selection)
            options = {k: v for k, v in s.options.items() if k in ('prompts', 'disabled_tools', 'selection')} | options
            kept = {k: v for k, v in options.items() if k != 'api_key'}
            s.kind, s.label, s.options = kind, label, dict(options)
            with self.net.store.tx() as db:
                db.execute("UPDATE helpers SET kind=?, model=?, label=?, options=? WHERE id=?",
                           (kind, s.model, label, json.dumps(kept), s.id))
            return s
        with self.net.store.tx() as db:
            # Session history can include external text IDs; reserve numeric IDs without mixing SQLite text/integer ordering.
            # helper_sessions survives Remove; never recycle its helper_id for a new record.
            latest = db.execute("SELECT MAX(CAST(id AS INTEGER)) FROM (SELECT id FROM helpers UNION ALL "
                                "SELECT helper_id AS id FROM helper_sessions)").fetchone()[0] or 0
            floor = db.execute("SELECT value FROM settings WHERE key='helper-id-floor'").fetchone()
            rid = max(latest, int(floor['value']) if floor else 0) + 1
            db.execute("INSERT OR REPLACE INTO settings VALUES('helper-id-floor',?)", (str(rid),))
            db.execute("INSERT INTO helpers(id, project, kind, model, name, label, options, state, started_at) "
                             "VALUES(?,?,?,?,?,?,?,?,?)", (rid, slug, kind, str(options.get("model") or ""), name, label,
                                                         json.dumps(kept), "starting", time.time()))
        s = self.sessions[str(rid)] = Session(str(rid), kind, label, slug, name, dict(options))
        return s

    def _taken(self) -> set[str]:
        """Names in use: helpers working anywhere, and stopped ones still winding down (their thread releases their
        name's claim when it ends)."""
        return {s.agent_name for s in self.sessions.values()
                if s.state in LIVE or (s.thread is not None and s.thread.is_alive())}

    def _label(self, kind: str, name: str, options: dict) -> str:
        """What the GUI calls a helper: its name, unless its agent says otherwise (an API helper: its endpoint)."""
        used = {s.label for s in self.sessions.values() if s.kind == kind and s.state in LIVE}
        return agents.get(kind).label(name, options, used)

    # -- control

    def start(self, kind: str, slug: str, count: int = 1, options: dict | None = None) -> list[str]:
        # Creation only records the worker. Its thread synchronizes saved files before work.
        if (options or {}).get('focus_function') or (options or {}).get('task')=='assets':
            with self.net.progress.view():
                return self._start(kind, slug, count, options)
        return self._start(kind, slug, count, options)

    def change_model(self, sid: str, slug: str, kind: str, model: str) -> list[str]:
        """Replace one worker without changing the identity of its saved exchanges."""
        with self._model_change_lock:
            old = self.sessions.get(sid)
            if old is None or old.slug != slug or old.kind != kind:
                raise ValueError('This agent is no longer available in this project. Refresh Agents.')
            if agents.get(kind).uses_endpoints:
                raise ValueError('Start a new API agent with its endpoint settings instead.')
            if not isinstance(model, str) or not model.strip():
                raise ValueError('Choose a model before replacing this agent.')
            # Persist the result on the retained record: a repeated request must not
            # create another paid worker, including after reopening the app.
            replacement = old.options.get('model_replacement')
            if replacement:
                raise ValueError('This agent was already replaced. Change the new agent instead.')
            options = dict(old.options)
            options['model'] = model
            report_start('Validating and creating the replacement; the original is kept if creation fails…')
            ids = self.start(kind, slug, 1, options)
            old.options['model_replacement'] = ids[0]
            try:
                self._save(old)
            except Exception:
                old.options.pop('model_replacement', None)
                for replacement_id in ids:
                    self.stop(replacement_id)
                raise
            report_start('Stopping the original agent; its history and saved work are retained…')
            self.stop(sid)
            return ids

    def _start(self, kind: str, slug: str, count: int = 1, options: dict | None = None) -> list[str]:
        if getattr(self, 'source_update_pending', False):
            raise ValueError('A source update is queued. Cancel it before adding new agents.')
        report_start("Validating worker selection…")
        options = dict(options or {})
        options["selection"] = self.net.validate_selection(options.get("selection"))
        from . import automatic_assignment, focused_agents
        options = focused_agents.configure(self.net,slug,options,count)
        from . import boundary_investigations
        options = boundary_investigations.configure(self.net,slug,options,count)
        from . import asset_agents
        options = asset_agents.configure(self.net,slug,options,count)
        from . import data_agents
        options = data_agents.configure(self.net,slug,options,count)
        from . import port_agents
        options = port_agents.configure(self.net,slug,options,count)
        from . import dev_boot_agents
        options = dev_boot_agents.configure(self.net,slug,options,count)
        from . import global_polish
        options = global_polish.configure(self.net, slug, options, count)
        from . import filing_agents
        options = filing_agents.configure(self.net, slug, options, count)
        from . import playthrough_agents
        options = playthrough_agents.configure(self.net, slug, options, count)
        if type(options.get('focus_near_matches', False)) is not bool:
            raise ValueError('Focusing on stuck near-matches must be true or false.')
        if not options.get('focus_near_matches') or options.get('task') or options.get('focus_function'):
            options.pop('focus_near_matches', None)
        if type(options.get('automatic_assignment', False)) is not bool:
            raise ValueError('Automatic assignment must be true or false.')
        if not automatic_assignment.configured(options):
            options.pop('automatic_assignment', None)
        agent = agents.get(kind)  # (an unknown kind is a ValueError that says which there are)
        if agent.id != kind:
            kind = agent.id
            if not agent.alias_model_compatible:
                options.pop("model", None)  # a legacy Gemini CLI model name may mean nothing to Antigravity
        if options.get('focus_id'):
            # a focused run with no model or effort chosen starts on the connector's strongest (Agent.focus_model)
            if not options.get('model') and agent.focus_model and not agent.config_model():
                options['model'] = agent.focus_model
            if (agent.takes_effort and agent.focus_effort and not options.get('effort')
                    and '#' not in str(options.get('model') or '')):
                options['effort'] = agent.focus_effort
        configured = str(options.get('model') or agent.config_model() or '')
        resolved = agent.resolve_known_model(configured, agent.models(_which(agent.command), run=False) if agent.command else [])
        if why := agent.validate_model(resolved):
            raise ValueError(why)
        if options.get('model') or resolved != configured:
            options['model'] = resolved
        if self._down:
            raise ValueError("decompdecomp is quitting")
        # A helper keeps the model it starts on (#204): one started on the CLI's own default records that default
        # now, so that changing the default later in the CLI's settings doesn't silently switch a resumed helper
        # while its name still says the old model. The default as the CLI's settings spell it may not be a model id
        # its command line takes (Antigravity's is a display name): resolve_model maps it from what the CLI last
        # listed, or returns "" when it can't, and then the helper stays unpinned and starts on the CLI's default as
        # before. An API helper's model is its endpoint's and is recorded there.
        chosen = str(options.get("model") or "")
        name_model = chosen
        if agent.command and not chosen:
            name_model = str(agent.default_model(options) or "")
            if name_model:
                pinned = agent.resolve_model(name_model, _which(agent.command))
                if pinned:
                    options["model"] = name_model = pinned
        ids = []
        report_start("Preparing the project before creating workers…")
        if not options.get("focus_id") and options.get("task") not in NOT_MATCHING:
            self._prepare(slug)
        report_start("Waiting for the worker registry, then reserving new identities…")
        with self._lock:
            for index in range(max(1, min(int(count), MAX_AT_ONCE))):
                report_start(f"Creating worker {index+1} / {max(1, min(int(count), MAX_AT_ONCE))}…")
                model = name_model
                if options.get("effort") and "#" not in model:  # an effort is a record of its own, as with the others
                    model = f"{model}#{options['effort']}"
                # A new helper must never inherit attempts credited to an old identity.
                reserved = self._taken() | {x.agent_name for x in self.sessions.values()}
                reserved |= {r['name'] for r in self.net.store.all('SELECT name FROM agents')}
                reserved |= {r['agent'] for r in self.net.store.all('SELECT DISTINCT agent FROM helper_sessions')}
                reserved |= {r['key'].removeprefix('helper-name:') for r in self.net.store.all(
                    "SELECT key FROM settings WHERE key LIKE 'helper-name:%'")}
                other_accounts = {s.agent_name for s in self.sessions.values() if s.slug == slug
                                  and s.options.get("account_id", "") != options.get("account_id", "")}
                name = helper_name(kind, model, reserved | other_accounts)
                s = self._record(slug, kind, name, self._label(kind, name, options), options)
                s.restarts = 0
                report_start(f"Launching {s.label}…")
                self._launch(s)
                ids.append(s.id)
        return ids

    def rename(self, sid: str, label: str) -> str:
        """Change the display name without changing tokens, claims or attribution."""
        if not isinstance(label, str) or not label.strip() or len(label.strip()) > 80 or any(ord(c) < 32 for c in label):
            raise ValueError("Enter an agent name of 1–80 characters without control characters.")
        with self._lock:
            s = self.sessions.get(sid)
            if s is None:
                raise ValueError("This agent no longer exists. Refresh the agents list.")
            s.label = label.strip()
            self._save(s)
            return s.label

    def retry_provider(self, sid):
        with self._lock:
            s=self.sessions.get(sid)
            if s is None:raise ValueError('This agent no longer exists. Refresh the agents list.')
            if s.stop.is_set() or s.state!='waiting' or not s.provider_waiting:
                raise ValueError('This agent is not waiting for a provider limit.')
            s.provider_retry_requested=True
            self._set(s,'waiting','Provider retry requested; checking within 30 seconds',time.time()+30,
                      'This worker will retry once. A successful session clears the cooldown it observed.')
        return {'requested':True}

    def retry_paused(self, sid, limit=5, log=lambda *_: None):
        from . import retry_paused
        with self._lock:
            session=self.sessions.get(sid)
            if session is None:raise ValueError('This agent no longer exists. Refresh the agents list.')
            if session.options.get('task') in NOT_MATCHING or session.options.get('focus_id'):
                raise ValueError('Retry paused functions applies to agents that work through a queue.')
            slug, name = session.slug, session.agent_name
        agent=self.net.attribution_agent(name)
        return retry_paused.retry(self.net,slug,agent,limit,log=log)

    def set_selection(self, sid: str, policy: dict, per_session: int | None = None) -> dict:
        with self._lock:
            s = self.sessions.get(sid)
            if s is None:
                raise ValueError("This agent no longer exists. Refresh the agents list.")
            if per_session is not None and (type(per_session) is not int or not 1 <= per_session <= 20):
                raise ValueError("Functions per session must be a whole number from 1 to 20.")
            policy = self.net.validate_selection(policy)
            if s.options.get('focus_id'):
                if per_session is not None:
                    raise ValueError('Focused agents work on their assigned function. Set the try limit when starting a focused agent.')
                disabled = policy.get('disabled_tools', (s.options.get('selection') or {}).get('disabled_tools', []))
                policy = {**(s.options.get('selection') or {}), 'disabled_tools': disabled}
            if 'disabled_tools' not in policy and 'disabled_tools' in (s.options.get('selection') or {}):
                policy = {**policy, 'disabled_tools':s.options['selection']['disabled_tools']}
            policy = self.net.set_selection(s.slug, s.agent_name, policy)
            if per_session is not None:
                s.options["per_session"] = per_session
            s.options["selection"] = policy
            with self.net.store.tx() as db:
                kept = {k: v for k, v in s.options.items() if k != "api_key"}
                db.execute("UPDATE helpers SET options=? WHERE id=?", (json.dumps(kept), s.id))
            return policy

    def set_prompts(self, sid, overrides):
        from .prompt_settings import validate
        overrides = validate(overrides)
        with self._lock:
            session = self.sessions.get(sid)
            if session is None:
                raise ValueError('This agent no longer exists. Refresh the agents list.')
            session.options['prompts'] = overrides
            with self.net.store.tx() as db:
                kept = {k:v for k,v in session.options.items() if k != 'api_key'}
                db.execute('UPDATE helpers SET options=? WHERE id=?', (json.dumps(kept), session.id))

    def app_instructions(self, session):
        if session.options.get("task")=="assets":
            from .asset_agents import INSTRUCTIONS
            return INSTRUCTIONS
        if session.options.get('task') == 'boundary':
            from .boundary_investigations import INSTRUCTIONS
            return INSTRUCTIONS
        from . import automatic_assignment, focused_agents
        from .prompt_settings import for_session
        instructions = for_session(self.net, session)['instructions']
        if session.options.get('focus_id'):
            return focused_agents.prompt(session) + '\n\n' + instructions
        if automatic_assignment.configured(session.options):
            return automatic_assignment.INSTRUCTIONS + '\n\n' + instructions
        return instructions

    def instructions_for(self, agent, slug):
        for session in list(self.sessions.values()):
            if session.agent_name == agent.name and session.slug == slug:
                return self.app_instructions(session)
        from .prompt_settings import effective
        return effective(self.net, {})['instructions']

    def set_tool(self, sid, name, enabled):
        from .tool_policy import validate
        validate([name])
        if type(enabled) is not bool:
            raise ValueError('Tool enabled must be true or false.')
        with self._lock:
            session = self.sessions.get(sid)
            if session is None:
                raise ValueError('This agent no longer exists. Refresh the agents list.')
            policy = dict(session.options.get('selection') or {})
            blocked = set(policy.get('disabled_tools', []))
            blocked.discard(name) if enabled else blocked.add(name)
            return self.set_selection(sid, {**policy, 'disabled_tools':sorted(blocked)})

    def _launch(self, s: Session) -> None:
        self.net.set_selection(s.slug, s.agent_name, s.options.get("selection"))
        s.stop = threading.Event()
        s.state, s.why, s.todo, s.until, s.stopped_by, s.error = "starting", "", "", None, "", ""
        s.signed_out = s.throttled = s.limited = s.auth_failed = False
        s.configuration_error = False
        s.cooldown_observed = 0
        s.continuation_attempts, s.continuation_note = 0, ""
        s.output_limit_retries = 0
        s.started_at = time.time()
        if s.options.get('focus_id'):
            from .focused_agents import begin
            begin(s)
        self._save(s)
        s.thread = threading.Thread(target=self._run, args=(s,), daemon=True, name=f"agent-{s.agent_name}")
        s.thread.start()

    def matched_elsewhere(self, agent_id, function, project_id):
        """Rotate only the displaced matching worker after the exact match commits."""
        row=self.net.store.one('SELECT name FROM agents WHERE id=?',agent_id)
        proj=self.net.store.one('SELECT slug FROM projects WHERE id=?',project_id)
        if not row or not proj:return
        if self.net.project_store(project_id).one("SELECT 1 FROM claims c JOIN functions f ON f.id=c.function_id "
                              "WHERE c.agent_id=? AND f.status='open'",agent_id):
            return  # the worker already moved on; do not interrupt its new function
        from .session_recovery import completed
        with self._lock:
            for s in self.sessions.values():
                if (s.agent_name!=row['name'] or s.slug!=proj['slug'] or s.state!='working'
                        or s.stop.is_set() or s.options.get('task') in NOT_MATCHING):continue
                s.rotated=True
                completed(s,self.net)
                s.continuation_note=function+' was matched and saved by another operation. Claim a different eligible function.'
                s.push('info',s.continuation_note)
                if s.proc is not None:_terminate(s.proc)

    def restart(self, sid: str) -> None:
        """Start a stopped or paused helper again, by hand."""
        with self._lock:
            s = self.sessions.get(sid)
            if s is None:
                raise ValueError("no such helper")
            if s.state in LIVE:
                return
            if s.thread is not None and s.thread.is_alive():
                raise ValueError(f"{s.agent_name} is still stopping: try again in a moment")
            if s.agent_name in self._taken():
                raise ValueError(f"{s.agent_name} works on another game right now: start a new helper instead")
            options = self.options_now(s.kind, dict(s.options))
            if options is None:
                raise ValueError("its account or API endpoint was removed: start a new helper and choose another one")
            # Start again gives the same function a fresh budget. Provider and
            # app restarts keep the current run's allowance.
            for key in ('focus_until', 'focus_since', 'focus_tries_used'):
                options.pop(key, None)
            s.options, s.restarts = options, 0
            if not s.options.get("focus_id") and s.options.get("task") not in NOT_MATCHING:
                self._prepare(s.slug)
            self._launch(s)

    def restart_project(self, slug: str) -> dict:
        """Restart stopped or paused helpers and report any that need attention."""
        with self._lock:
            restartable = [s for s in self.sessions.values() if s.slug == slug and s.state not in LIVE
                           and not s.configuration_error]
        restarted = []
        errors = []
        for session in restartable:
            with self._lock:
                if (self.sessions.get(session.id) is not session or session.state in LIVE
                        or session.configuration_error):
                    continue
                try:
                    self.restart(session.id)
                except (ValueError, NetworkError) as error:
                    errors.append({"label": session.label, "message": str(error)})
                else:
                    restarted.append(session.id)
        return {"restarted": restarted, "errors": errors}

    def resume(self) -> list[str]:
        """Resume saved helpers without holding the UI's agent-state lock during project synchronization."""
        ids = []
        with self._lock:
            pending = [s for s in self.sessions.values() if resumable(s)]
        for number, s in enumerate(pending, 1):
            if self._down:
                break
            thread_status.set(f"Restarting helper {number} of {len(pending)} ({getattr(s, 'agent_name', '') or s.id}): opening its project",
                              project=s.slug)
            try:
                self.net.project_row(s.slug)
            except NetworkError:
                continue
            options = self.options_now(s.kind, dict(s.options))
            if options is not None and not options.get("focus_id") and options.get("task") not in NOT_MATCHING:
                thread_status.set(f"Restarting helper {number} of {len(pending)} ({getattr(s, 'agent_name', '') or s.id}): preparing its project",
                                  project=s.slug)
                self._prepare(s.slug)
            with self._lock:
                if self._down or not resumable(s):
                    continue
                if options is None:
                    s.stopped_by, s.why = BY_ITSELF, "its account or API endpoint was removed"
                    self._save(s)
                    continue
                s.options = options
                self._launch(s)
                ids.append(s.id)
        return ids

    def _prepare(self, slug: str) -> None:
        """Before agents claim: free matches from identical code (twins, in the background: what they'd match is
        left for last meanwhile), and on a GameCube/Wii decomp where code has no source file yet, files for it
        (start_files, checked against the game's checksum), or they'd all share the few hard functions left."""
        try:
            report_start("Refreshing identical-function matches; saved-file verification may need to finish first…")
            with thread_status.step("Refreshing identical-function matches (waits for saved-file verification)",
                                    project=slug):
                self.net.twins.refresh(slug)
            report_start("Preparing background permutation work…")
            with thread_status.step("Starting the background permuter", project=slug):
                self.net.permuter.start(slug, automatic=True)  # near misses agents leave, on spare CPU
        except Exception:  # agents work without them
            log.exception("twins or the permuter didn't start for %s", slug)
        with self._lock:
            if slug in self._prep:
                return
        try:
            if not self.net.fork_slug(slug):
                return
            _, fp, cfg = self.net.forks.get(slug)
            if not (self.net.forks.uncovered(slug) or {}).get("functions") or not fp.linkable():
                return
        except Exception:  # agents work on what has files
            return
        with self._lock:
            if slug in self._prep:
                return
            done = self._prep[slug] = threading.Event()

        def run() -> None:
            try:
                self.net.forks.start_files(slug, log=lambda *_: None)
            except Exception:  # the agents still work on what has files
                log.exception("start_files failed for %s", slug)
            finally:
                done.set()
                with self._lock:
                    self._prep.pop(slug, None)

        threading.Thread(target=run, daemon=True, name=f"start-files-{slug}").start()

    def running(self) -> list[str]:
        """The helpers working right now."""
        return [s.id for s in self.sessions.values() if s.state in LIVE]

    def stop(self, sid: str | None = None, by: str = BY_YOU) -> None:
        """Stop one helper (by the user, unless `by` says otherwise), or all of them (no `sid`: the app is quitting,
        and they carry on when it starts again). Its function is free at once, not when its thread notices (an API
        helper waits on its model meanwhile, and its claim showed up as a "connected agent")."""
        by = BY_QUIT if sid is None else by
        for s in list(self.sessions.values()):
            if sid not in (None, s.id):
                continue
            if s.state in LIVE:
                s.stopped_by = by
                s.push('termination', 'App requested termination: '+{BY_YOU: 'user stopped this helper', BY_QUIT: 'app shutdown/restart'}.get(by, str(by)))
            if by == BY_QUIT and s.state in LIVE:
                from .session_recovery import checkpoint
                checkpoint(self.net, s)
                self._save(s)
            s.stop.set()
            proc = s.proc
            if proc is not None and proc.poll() is None:
                _terminate(proc)
            with self._lock:
                if s.state in LIVE:
                    s.state, s.stopped_by, s.until, s.todo = "stopped", by, None, ""
                    s.why = {BY_YOU: "stopped by you", BY_QUIT: "decompdecomp closed while it worked"}.get(by, s.why)
                    self._save(s)
            self._release(s)

    def stop_project(self, slug: str) -> None:
        """Stop every helper working on one project (by the user)."""
        for s in list(self.sessions.values()):
            if s.slug == slug and s.state in LIVE:
                self.stop(s.id)

    def remove(self, sid: str) -> None:
        """Stop a helper and clear its transcripts; saved work, attribution and cost totals remain."""
        session=self.sessions.get(sid)
        self.stop(sid)
        # Backfill lifetime tool counters before dropping the older exchanges they may still depend on.
        from . import tool_policy
        tool_policy.ensure(self.net)
        split = session is not None and self.net.project_store(session.slug) is not self.net.store
        if split:
            # Commit the removal marker before dropping shared configuration. If
            # the catalog write fails, retrying Remove is safe and late callbacks
            # remain blocked. Never acquire a project writer inside the catalog's.
            self.transcripts.clear_helper(sid,session.slug,session.agent_name)
        with self.net.store.tx() as db:
            if session is not None and not split:
                self.transcripts.clear_helper(sid,session.slug,session.agent_name)
            db.execute("DELETE FROM helpers WHERE id=?", (sid,))
            db.execute("DELETE FROM settings WHERE key=?", ("helper-conversation:" + sid,))
            db.execute("DELETE FROM helper_user_messages WHERE helper_id=?", (sid,))
        if session is not None and hasattr(self, "_pending_user_helpers"):
            self._pending_user_helpers.discard((session.slug, sid))
        self.sessions.pop(sid, None)

    def remove_paused(self, slug: str) -> int:
        """Forget only paused helpers on this project, without removing one restarted meanwhile."""
        with self._lock:
            paused = [s.id for s in self.sessions.values() if s.slug == slug and s.state == "paused"]
            for sid in paused:
                self.remove(sid)
        return len(paused)

    def remove_stopped(self, slug: str) -> int:
        """Forget the helpers on this project that are no longer live, without touching a running one.
        Saved work, attribution and cost totals remain: only the sessions, their transcripts and conversation
        settings go."""
        with self._lock:
            stopped = [s.id for s in self.sessions.values() if s.slug == slug and s.state not in LIVE]
            for sid in stopped:
                self.remove(sid)
        return len(stopped)

    def costs(self, slug: str) -> list[dict]:
        """What each model's helpers spent on a project and what they matched (helper_sessions): which models to run
        more of. Cheapest per match first; models with no match last. A model spinning in the last SPIN_WINDOW gets
        `advice` (spin_advice) and the `advice_model` it is about, from its decompiling sessions only: polishing
        compiles matched code and matches nothing new, so a model run only to polish an Xbox game was told its 1,282
        compiles of a day had made no match. The GUI dismisses advice by model (#131): its sentence carries counts that
        change as helpers work."""
        query = ("SELECT kind, model, COUNT(*) AS sessions, SUM(usd) AS usd, SUM(tokens) AS tokens, SUM(matches) AS "
                 "matches, SUM(compiles) AS compiles, SUM(input_tokens) AS input_tokens, SUM(cache_read_tokens) AS cache_read_tokens, "
                 "SUM(cache_write_tokens) AS cache_write_tokens, SUM(output_tokens) AS output_tokens FROM helper_sessions WHERE project=? AND started_at >= ? {} "
                 "GROUP BY kind, model")
        self.transcripts.for_project(slug)
        rows = self.net.project_store(slug).all(query.format(""), slug, 0)
        recent = [dict(r) for r in self.net.project_store(slug).all(query.format("AND task NOT IN (" + ",".join(f"'{task}'" for task in sorted(NOT_MATCHING)) + ")"), slug,
                                                      time.time() - SPIN_WINDOW)]
        advice = spin_advice(recent)
        from ..claim_routing import model_results
        from ..network import model_of
        names = {row["id"]: row["name"] for row in self.net.store.all("SELECT id,name FROM agents")}
        cohorts = model_results(self.net.project_store(slug), slug, time.time(), names)
        live = self._live_counts(slug, {name: aid for aid, name in names.items()})
        out = []
        for r in rows:
            said = advice.get((r["kind"], r["model"]), "")
            extra = live.get((r["kind"], r["model"]), (0, 0))
            r = dict(r) | {"matches": (r["matches"] or 0) + extra[0], "compiles": (r["compiles"] or 0) + extra[1]}
            out.append(r | {"usd": r["usd"] or 0.0, "tokens": r["tokens"] or 0,
                                  "claim_results": cohorts.get(model_of(helper_name(r["kind"], r["model"], set())), []),
                                  "advice": said, "advice_model": (r["model"] or r["kind"]) if said else ""})
        # a model without a price (the API helper counts only tokens) isn't free: priced models by dollars a match,
        # then the rest by tokens a match, then those that matched nothing
        return sorted(out, key=lambda r: (r["matches"] == 0, r["usd"] == 0,
                                          (r["usd"] or r["tokens"]) / r["matches"] if r["matches"] else 0))

    def _live_counts(self, slug: str, ids: dict) -> dict:
        """Matches and compiles of sessions still running, by (kind, model). A session's row gets its counts only
        when it ends (_session_end), so a model whose helpers matched functions in a session still going showed
        "0 matches · no match yet"."""
        store = self.net.project_store(slug)
        counts = {}
        for r in store.all("SELECT kind, model, agent, started_at FROM helper_sessions WHERE project=? AND ended_at IS NULL",
                           slug):
            aid = ids.get(r["agent"])
            if aid is None:
                continue
            matches = store.one("SELECT COUNT(*) AS n FROM events WHERE agent_id=? AND kind='match' AND created_at>=?",
                                aid, r["started_at"])["n"]
            compiles = store.one("SELECT COUNT(*) AS n FROM attempts WHERE agent_id=? AND created_at>=?",
                                 aid, r["started_at"])["n"]
            m, c = counts.get((r["kind"], r["model"]), (0, 0))
            counts[(r["kind"], r["model"])] = (m + matches, c + compiles)
        return counts

    def forget_project(self, slug: str) -> None:
        """A project is removed: its helpers stop and their records go with it."""
        for s in list(self.sessions.values()):
            if s.slug == slug:
                self.remove(s.id)

    def request_shutdown(self) -> None:
        """Signal all workers before touching a transcript, database or manager mutex."""
        if self._down:return
        self._down = True
        self._shutdown_sessions = list(self.sessions.values())
        self._shutdown_live = {s.id for s in self._shutdown_sessions if s.state in LIVE}
        self._shutdown_groups = set()
        self._shutdown_processes = [s.proc for s in self._shutdown_sessions]  # retain Windows handles until cleanup ends
        for s,proc in zip(self._shutdown_sessions,self._shutdown_processes):
            s.stop.set()
            if s.id in self._shutdown_live:
                s.state, s.stopped_by, s.until, s.todo = 'stopped', BY_QUIT, None, ''
                s.why = 'decompdecomp closed while it worked'
            if proc is not None and proc.poll() is None:
                self._shutdown_groups.add(proc.pid)
                _terminate(proc)

    def close_rooms(self) -> None:
        if getattr(self, '_shutdown_rooms_closed', False):return
        self._shutdown_rooms_closed = True
        try:self.on_stop()
        except Exception:log.exception('closing rooms while quitting failed')

    def shutdown(self, *, notify=lambda _:None, timeout=30) -> None:
        """End processes first, then checkpoint/release helpers in database batches."""
        self.request_shutdown()
        if getattr(self, '_shutdown_finished', False):return
        from .agent_shutdown import persist
        deadline = time.monotonic() + timeout
        self.close_rooms()
        notify('Ending remaining agent process groups')
        _end_groups(self._shutdown_groups | self._strays())
        try:
            persist(self, deadline, notify)
        finally:
            self._shutdown_finished = True

    def _strays(self) -> set[int]:
        """Process groups of processes this app's helpers started, found by HELPER_ENV in their environment."""
        if sys.platform == "darwin":
            try:
                processes = subprocess.run(["ps", "eww", "-axo", "pid=,pgid=,command="], capture_output=True,
                                           text=True, timeout=10)
            except (OSError, subprocess.TimeoutExpired):
                return set()
            if processes.returncode:
                return set()
            mark = f"{HELPER_ENV}={self.home}"
            groups = set()
            for line in processes.stdout.splitlines():
                parts = line.split(None, 2)
                if len(parts) == 3 and parts[0].isdigit() and parts[1].isdigit() and int(parts[0]) != os.getpid():
                    if mark + " " in parts[2] or parts[2].endswith(mark):
                        groups.add(int(parts[1]))
            return groups
        # Linux exposes child environments through /proc. On Windows there is no equivalent filesystem, so there
        # are no stray groups to recover here; the live sessions are still stopped through their Popen handles.
        if not PROCFS.is_dir():
            return set()
        mark = f"{HELPER_ENV}={self.home}".encode()
        out = set()
        for d in PROCFS.iterdir():
            if not d.name.isdigit() or int(d.name) == os.getpid():
                continue
            try:
                if mark in (d / "environ").read_bytes().split(b"\0"):
                    out.add(os.getpgid(int(d.name)))
            except (OSError, ProcessLookupError):
                continue
        return out

    def reset_metrics(self, sid: str) -> dict:
        from .agent_metrics import reset
        return reset(self, sid)

    def snapshot(self, since: dict | None = None, *, project: str | None = None) -> list[dict]:
        from .agent_metrics import results
        since = since or {}
        sessions = [s for s in list(self.sessions.values()) if project is None or s.slug == project]
        board = {}
        for slug in {s.slug for s in sessions}:
            selected = [s for s in sessions if s.slug == slug]
            # A global overview and a project poll can overlap. Share one refresh per project.
            with self._metrics_locks.setdefault(slug, threading.RLock()):
                cache = getattr(self, '_metrics_cache', {})
                key = tuple((s.id, s.agent_name, s.options.get('_metrics', {}).get('attempt', 0),
                             s.options.get('_metrics', {}).get('event', 0)) for s in selected)
                pid = self.net.project_row(slug)['id']
                revision = self.net.project_store(pid).one('SELECT revision FROM history_revisions WHERE project_id=?', pid)
                signature = revision['revision'] if revision else 0
                old = cache.get(slug)
                if old is None or old[0] != (key, signature) or time.monotonic() - old[1] > 5:
                    old = ((key, signature), time.monotonic(), results(self.net, slug, selected))
                    cache[slug] = old
                board.update(old[2])
                self._metrics_cache = cache
        out = []
        for s in sessions:
            row = s.snapshot(int(since.get(s.id, 0)))
            from . import session_history
            history_version, records = session_history.records(self.net,s.id,s.agent_name,project=s.slug)
            from .agent_metrics import lifetime_cost
            row["estimated_cost"] = lifetime_cost(self, s, history_version, records)
            baseline = s.options.get('_metrics', {})
            row['metrics'] = board.get(s.agent_name, {})
            row['metrics_since'] = baseline.get('at')
            row['efficiency']=session_history.efficiency(self.net,s.id,s.agent_name,history_version,baseline.get('at',0),records,project=s.slug)
            row['metrics_after'] = baseline.get('attempt', 0)
            row['lifetime_tokens'] = s.tokens
            for key in ('tokens', 'usd', 'runs', 'restarts'):
                row[key] = max(0, row[key] - baseline.get(key, 0))
            if baseline:
                # Provider totals may arrive only at session end. The display counts
                # usage reported after reset, never guesses how to split an active call.
                old_cost = baseline.get('estimated_cost')
                cost = row['estimated_cost']
                row['estimated_cost'] = (max(0, cost - old_cost) if cost is not None and old_cost is not None
                                         else 0 if row['tokens'] == 0 else None)
            out.append(row)
        return out

    def project_of(self, agent_id: int) -> str | None:
        return self.assignments.get(agent_id)

    # -- which agents are installed

    def detected(self) -> list[dict]:
        """The agents installed and their models, as last found, at once: finding out runs every agent's CLI (seconds),
        so it happens in the background, at start and on refresh_detected(). Before the first look ends: where the
        agents are, without their models."""
        with self._lock:
            found = self._found
        return detect(quick=True) if found is None else found

    def detecting(self) -> bool:
        return self._finding is not None and self._finding.is_alive()

    def refresh_detected(self, wait: bool = False) -> None:
        """Look again which agents are installed (an agent installed, a sign-in added a model), in the background."""
        def find() -> None:
            try:
                found = detect()
            except Exception:  # the launcher still shows what's installed
                log.exception("finding the installed agents failed")
                found = detect(quick=True)
            with self._lock:
                self._found = found

        with self._lock:
            if not self.detecting():
                self._finding = threading.Thread(target=find, daemon=True, name="detect-agents")
                self._finding.start()
            finding = self._finding
        if wait:
            finding.join()

    # -- the loop

    def _progress(self, agent_id: int, *, project=None) -> int:
        """Recorded attempts plus completed diagnostic builds; administrative events are not compilation."""
        store = self.net.project_store(project) if project is not None else self.net.store
        row = store.one(
            "SELECT COUNT(*) AS n FROM attempts WHERE agent_id=?", agent_id)
        return row["n"] + getattr(self.net, "_session_diagnostic_compiles", {}).get(agent_id, 0)

    def _left(self, slug: str, task: str = "") -> int:
        """What the session's task has left in the project: open functions, or for polishing, matched ones it can
        still take (app/readable.py)."""
        proj = self.net.project_row(slug)
        if task == "assets":
            from .asset_agents import left
            return left(self.net,slug)
        if task == "readable":
            return self.net.readability.left(proj)
        if task == "data":
            from .data_agents import left
            return left(self.net, slug)
        if task == "port":
            from .port_agents import left
            return left(self.net, slug)
        if task == "boot":
            from .dev_boot_agents import left
            return left(self.net, slug)
        if task == "globals":
            from .global_polish import left
            return left(self.net, slug)
        if task == "filing":
            from .filing_agents import left
            return left(self.net, slug)
        if task == "playthrough":
            from .playthrough_agents import left
            return left(self.net, slug)
        row = self.net.project_store(proj["id"]).one("SELECT COUNT(*) AS n FROM functions WHERE project_id=? AND status='open' AND (size IS NULL OR size > 0)", proj["id"])
        return row["n"]

    def _ruled_out(self, slug: str, agent_name: str) -> int:
        """How many functions are open when this helper said of every one that no C makes it (0 otherwise): the claim
        order never hands them back to it (Network.claim_row), so a session could only find nothing to do. Its
        sessions failed one after another into a pause (FAST_FAILURES_TO_PAUSE) instead, on a demo whose last open
        function was a hand-written helper both agents of one model had ruled out."""
        proj = self.net.project_row(slug)
        waiting = self.net.awaiting_verdict(proj)
        n = self._left(slug)
        return n if n and sum(agent_name in said for said in waiting.values()) == n else 0

    def account(self, s: Session, usage: dict) -> None:
        """Add what a session spent to the helper, the session and the project (kept in its config)."""
        if s.record:
            s.record("usage", usage)
        if usage.get('coverage') in {'partial','complete'}:
            s.usage['coverage'] = usage['coverage']
        usd = float(usage.get("usd") or 0)
        parts = {k: int(usage.get(k) or 0) for k in TOKEN_KINDS}
        total = sum(parts.values()) or int(usage.get("tokens") or 0)
        for k, n in parts.items():
            s.usage[k] += n
        s.usage["usd"] += usd
        s.usage["tokens"] += total
        s.usage["turns"] += int(usage.get("turns") or 0)
        s.usd += usd
        s.tokens += total
        if usd or total:
            with _spend_lock:
                kept = self.__dict__.setdefault('_spend_pending', {}).setdefault(s.slug, [0.0, 0])
                kept[0] += usd
                kept[1] += total
            self._flush_spend()

    def _flush_spend(self) -> None:
        """Add the spend sessions reported to their projects' config. A read of the project row that waits on another
        thread's build (ReadPending) keeps it for the next report or budget check: a helper whose run had finished
        was ended as failed for that, and its spend never counted. A write that finds the database locked behind
        another long write is kept the same way (a crash report: "database is locked" failed a finished helper)."""
        with _spend_lock:
            due, self.__dict__['_spend_pending'] = self.__dict__.get('_spend_pending') or {}, {}
        for slug, (usd, tokens) in due.items():
            try:
                self.net.add_spend(slug, usd, tokens)
            except (ReadPending, sqlite3.OperationalError) as error:
                if isinstance(error, sqlite3.OperationalError) and not any(
                        word in str(error).lower() for word in ('locked', 'busy')):
                    raise
                log.info('Spend for %s waits for its project database; it is added at the next report', slug)
                with _spend_lock:
                    kept = self.__dict__.setdefault('_spend_pending', {}).setdefault(slug, [0.0, 0])
                    kept[0] += usd
                    kept[1] += tokens

    def rename_account(self, aid: str, name: str) -> None:
        """An account's label is local UI text: update its helpers without restarting or changing their login."""
        with self._lock:
            for session in list(self.sessions.values()):
                if session.options.get("account_id") != aid:
                    continue
                session.options["account_name"] = name
                kept = {k: v for k, v in session.options.items() if k != "api_key"}
                with self.net.store.tx() as db:
                    db.execute("UPDATE helpers SET options=? WHERE id=?", (json.dumps(kept), session.id))

    def account_usage(self) -> list[dict]:
        """Finished sessions recorded here, across projects, even after their helper records were removed."""
        rows = self.net.store.all("SELECT kind, account_id, MAX(account_name) AS name, SUM(tokens) AS tokens, "
                                  "SUM(usd) AS usd, COUNT(*) AS sessions FROM helper_sessions "
                                  "WHERE ended_at IS NOT NULL GROUP BY kind, account_id")
        supported = {a.id for a in agents.AGENTS if a.uses_accounts}
        return [dict(r) for r in rows if r["kind"] in supported]

    def over_budget(self, slug: str) -> float | None:
        """The budget (USD) when the project's agents have spent it, else None."""
        cap = self.budget()
        if cap:
            self._flush_spend()
        spent = (self.net.spend(slug) or {}).get("usd", 0)
        return cap if cap and spent >= cap else None

    def _set(self, s: Session, state: str, why: str = "", until: float | None = None, todo: str = "") -> None:
        with self._lock:  # (stop() changes the state under it too)
            if s.stop.is_set() and state in LIVE:
                return  # stopped meanwhile: never back to work
            s.state, s.why, s.until, s.todo = state, why, until, todo
        self._save(s)

    def _selection_wait(self, s: Session, agent, counts: dict | None = None) -> tuple[tuple[str, str], int]:
        """Why a helper waits for work, and how many seconds until it looks again. Explaining it reads the project's
        shared metadata; when another thread is still building that (ReadPending), the helper waits a few seconds
        for it instead of its thread dying (an uncaught error ended a helper that was only waiting for work)."""
        try:
            return self.net.selection_wait_reason(s.slug, agent, counts=counts), 30
        except ReadPending:
            return METADATA_WAIT, 5

    def _wait(self, s: Session, why: str, until: float, todo: str = "", *, wall_clock=False) -> None:
        """Wait (unless stopped meanwhile), saying why and until when."""
        self._set(s, "waiting", why, until, todo)
        s.push("info", f"waiting until {datetime.fromtimestamp(until).astimezone().strftime('%d %b %Y %H:%M %Z')}: {why}")
        if wall_clock:
            # Event.wait uses an elapsed-time clock which can stop during system sleep.
            # Provider reset timestamps use wall time: recheck after wake/clock changes.
            from . import session_followups
            s.provider_waiting=True
            try:
                while not s.stop.is_set() and (remaining := until - time.time()) > 0:
                    if s.provider_retry_requested:break
                    if s.cooldown_observed and not session_followups.active_limit(self,s):break
                    s.stop.wait(min(30.0, remaining))
            finally:
                s.provider_waiting=False
                s.provider_retry_requested=False
            if not s.stop.is_set():
                self._set(s, "starting", "Checking provider availability")
        else:
            s.stop.wait(max(0.0, until - time.time()))

    def _pause(self, s: Session, why: str, todo: str = "") -> None:
        """It can't work until the user does something: it stops trying, says why and what to do."""
        self._set(s, "paused", why, None, todo)
        s.push("error", f"paused: {why}" + (f" {todo}" if todo else ""))
        self.net.record_event(s.slug, "paused", why, s.agent_name)  # the notification centre tells the user

    def _finish(self, s: Session, why: str) -> None:
        """It stopped by itself: nothing to do here any more."""
        s.stopped_by = BY_ITSELF
        self._set(s, "stopped", why)
        s.push("info", f"stopping: {why}")
        self.net.record_event(s.slug, "stopped", why, s.agent_name)

    def _room_away(self, s: Session) -> bool:
        """In a room whose host is away (or that hasn't let us in yet): wait, don't fail."""
        link = self.net.links.get(s.slug)
        if link is None or (not link.error and time.time() - link.last_ok <= ROOM_STALE):
            return False
        from . import deep_room
        if deep_room.offline(link) or (not link.error and link.last_ok):
            # Unreachable host: keep working on the local copy (claims, matches and releases fall back to it).
            note = f"room host unreachable ({link.error or 'no answer'}): working on open functions from the local copy"
            if s.why != note:
                s.push("info", note)
                self._set(s, "working", note)
            return False
        why = f"waiting for the room's host: {link.error or 'not reachable right now'}"
        if s.state != "waiting" or s.why != why:
            s.push("info", why)
            self._set(s, "waiting", why)
        try:
            link.sync()
        except Exception:  # still away: look again in a while
            pass
        s.stop.wait(ROOM_RETRY)
        return True

    def _run(self, s: Session) -> None:
        from . import asset_agents, boundary_investigations, focused_agents
        if s.options.get("task")=="assets":return asset_agents.run(self,s)
        if s.options.get("task") == boundary_investigations.TASK:
            return boundary_investigations.run(self,s)
        focused_agents.run(self,s)

    @agent_startup.current_projects
    def _run_work(self, s: Session) -> None:
        from . import automatic_assignment, focused_agents
        agent_startup.stage(s, "Reading project and worker settings")
        agent, token = self.net.local_agent(s.agent_name)
        self.net.set_selection(s.slug, agent.name, s.options.get("selection"))
        self.assignments[agent.id] = s.slug
        focused_agents.bind(self.net,s,agent)
        focused_agents.bind_conversion(self, s, agent)
        automatic_assignment.bind(self.net, agent, s)
        from . import asset_agents, boundary_investigations
        boundary_investigations.bind(self.net,s,agent)
        asset_agents.bind(self.net,s,agent)
        from . import data_agents
        data_agents.bind(self.net,s,agent)
        from . import port_agents
        port_agents.bind(self.net,s,agent)
        from . import dev_boot_agents
        dev_boot_agents.bind(self.net,s,agent)
        from . import global_polish
        global_polish.bind(self.net, s, agent)
        from . import filing_agents
        filing_agents.bind(self.net, s, agent)
        from . import playthrough_agents
        playthrough_agents.bind(self.net, s, agent)
        if not hasattr(self.net, '_agent_tool_tasks'): self.net._agent_tool_tasks = {}
        self.net._agent_tool_tasks[agent.id] = 'polishing' if s.options.get('task') == 'readable' else 'boundary' if s.options.get('task') == 'boundary' else 'assets' if s.options.get('task')=='assets' else 'data' if s.options.get('task')=='data' else 'port' if s.options.get('task')=='port' else 'boot' if s.options.get('task')=='boot' else 'globals' if s.options.get('task')=='globals' else 'filing' if s.options.get('task')=='filing' else 'playthrough' if s.options.get('task')=='playthrough' else 'matching'

        workdir = self.home / "agents" / s.agent_name
        workdir.mkdir(parents=True, exist_ok=True)
        s.push("info", f"{s.label} starting on {s.slug}")
        # Targeted work already has its input; unrelated matching preparation cannot unlock it.
        targeted = bool(s.options.get("focus_id")) or s.options.get("task") in NOT_MATCHING
        if not targeted and (prep := self._prep.get(s.slug)) is not None:
            agent_startup.stage(s, "Waiting for source preparation")
            self._set(s, "starting", "first giving the game's code without a source file one (about a minute)")
            prep.wait(PREP_WAIT)
        twins = getattr(getattr(self.net, "twins", None), "jobs", {}).get(s.slug)
        if not targeted and twins is not None and not twins.ordered.is_set():
            agent_startup.stage(s, "Waiting for function ordering")
            self._set(s, "starting", "Giving function ordering a brief head start")
            deadline = time.monotonic() + ORDER_WAIT
            while not twins.ordered.is_set() and (remaining := deadline - time.monotonic()) > 0:
                if s.stop.wait(min(ORDER_POLL, remaining)):
                    break
        s.tool_handshake_failures = 0
        failures = fast = throttles = limits = auths = connection_failures = transport_failures = 0
        no_progress_sessions = 0
        while not s.stop.is_set():
            if not focused_agents.ready(self,s,agent):continue
            if getattr(self, 'source_update_pending', False):
                why = 'Update ready: brief restart check (up to 15 seconds)'
                if s.why != why:
                    self._set(s, 'waiting', why, None,
                              'Your work is saved. Sessions resume after restart, or within 15 seconds if active work needs longer.')
                s.stop.wait(1)
                continue
            task = s.options.get("task") or ""
            if task=='assets':
                try:asset_ready=asset_agents.ready(self.net,s,agent)
                except network.NetworkError as error:
                    self._pause(s,str(error));break
                if not asset_ready and asset_agents.awaiting_peer(self.net,s,agent):
                    self._set(s,'waiting','Waiting for another worker’s discovery before independent review',None)
                    s.stop.wait(1)
                    continue
                if not asset_ready:
                    self._finish(s,'Asset discovery has no unclaimed work; review findings in ROM Explorer.')
                    break
            if task == 'boundary' and boundary_investigations.reported(self.net,s):
                self._finish(s,'Boundary recommendation saved; review it in Review function boundaries.')
                break
            if task != 'boundary' and self._left(s.slug, task) == 0:
                what = {'readable': 'polish', 'globals': 'polish', 'filing': 'file in a folder', 'data': 'write as C', 'port': 'fix for the PC',
                        'boot': 'find a dev boot for', 'playthrough': 'script a playthrough for'}.get(task, 'decompile')
                self._finish(s, f"nothing left to {what} here 🎉")
                break
            if task not in NOT_MATCHING and not s.options.get("focus_id") and (ruled := self._ruled_out(s.slug, agent.name)):
                self._finish(s, f"nothing left it can do: the {ruled} open function{'s' * (ruled != 1)} "
                                f"{'are ones' if ruled != 1 else 'is one'} it found no C makes. Set "
                                f"{'them' if ruled != 1 else 'it'} aside in {'their' if ruled != 1 else 'its'} panel, "
                                "or start a helper of another model to look")
                break
            agent_startup.stage(s, "Selecting eligible work")
            try:
                counts = self.net.selection_counts(s.slug, agent) if not s.options.get("focus_id") and task not in NOT_MATCHING else None
                policy = self.net.selection(s.slug, agent.name)
            except ReadPending:
                if s.stop.is_set():break
                self._wait(s, 'Waiting for project metadata before the next model request.', time.time()+5,
                           'This helper retries automatically when local metadata is ready.')
                continue
            if (counts is not None and not self.net._selection_size(policy)
                    and not policy.get("only_after_deep_permuter")
                    and (policy.get("match_below") is not None or policy.get("max_tries") or policy.get("model_untried"))):
                if not counts["selected"] and not self.net.project_store(s.slug).one(
                        "SELECT 1 FROM claims WHERE agent_id=?", agent.id):
                    below = policy.get("match_below")
                    why = f"no functions remain below {below:g}% match" if below is not None else "no functions remain unchecked by this model" if policy.get("model_untried") else "no functions remain within max tries"
                    self._pause(s, why + " for this worker (unscored functions also count)",
                                "Change Work selection, then press Start again.")
                    break
            if not s.options.get('focus_id') and task not in NOT_MATCHING and not counts['available'] and not self.net.project_store(s.slug).one(
                    'SELECT 1 FROM claims WHERE agent_id=?',agent.id):
                (why, todo), delay = self._selection_wait(s, agent, counts)
                self._wait(s, why, time.time()+delay, todo)
                continue
            try:
                cap = self.over_budget(s.slug)
            except ReadPending:  # (the spend lives in the project row, which another thread may be reading)
                if s.stop.is_set():break
                self._wait(s, METADATA_WAIT[0], time.time()+5, METADATA_WAIT[1])
                continue
            if cap is not None:
                self._finish(s, f"the agents on this project have spent the ${cap:.2f} budget (Setup)")
                break
            if self._room_away(s):
                continue
            if task not in {"boundary","assets"} and (broken := self._build_problem(s.slug)) is not None:
                self._pause(s, f"the project doesn't build on this computer, so no session starts: {broken}",
                            "Fix the project's setup (its page says what's wrong), then press Start again.")
                break
            from . import session_followups
            if (rejected := session_followups.configuration_error(self, s)):
                s.configuration_error = True
                self._pause(s, rejected, 'Choose another model; this configuration was rejected for this account. Restart the app after changing account access.')
                break
            if (shared_until := session_followups.cooldown(self, s)) is not None:
                s.cooldown_observed = shared_until
                self._wait(s, agents.get(s.kind).limit_wait_why(), shared_until + session_followups.stagger(s),
                           "Work resumes automatically after reset.", wall_clock=True)
                continue
            s.runs += 1
            with self._lock:
                if getattr(self, "source_update_pending", False):
                    continue
                self._set(s, "working")
            began = time.time()
            before = self._progress(agent.id, project=s.slug)
            asset_before=asset_agents.progress(self.net,s.slug,agent.id) if task=='assets' else 0
            activity_before = self.net.project_store(s.slug).one('SELECT COUNT(*) AS n FROM events WHERE agent_id=?',agent.id)['n'] if task in ('readable', 'globals', 'filing') else 0
            agent_startup.stage(s, "Preparing session records and prompt settings")
            row = self._session_begin(s)
            kind = agents.get(s.kind)
            try:
                if not kind.command:agent_startup.stage(s, "")
                ok = self._run_cli(s, token, workdir) if kind.command else kind.run(self, s, agent)
                while (ok and kind.command and kind.focus_resume
                       and (s.options.get('focus_id') or s.options.get('compact_context'))
                       and s.options.get('focus_conversation') and not s.stop.is_set()
                       and not s.limited and not s.throttled and not s.auth_failed
                       and (not s.options.get('focus_id') or not focused_agents.completion(self, s))
                       and (s.options.get('task') != 'playthrough' or self._left(s.slug, 'playthrough') > 0)
                       and not getattr(self, 'source_update_pending', False)):
                    s.push('info', 'Continuing the same conversation; provider context compaction stays enabled.')
                    if s.stop.wait(SESSION_GAP):break
                    ok = self._run_cli(s, token, workdir)
            except StartupMetadataPending:
                self._session_end(s, row, agent, began, 'stopped' if s.stop.is_set() else 'metadata_retry')
                if s.stop.is_set():break
                self._wait(s, 'Waiting for project metadata before the next model request.', time.time()+5,
                           'This helper retries automatically when local metadata is ready.')
                continue
            except ToolConnectionUnavailable as error:
                connection_failures += 1
                s.error = str(error)
                s.push('error', s.error)
                self._session_end(s, row, agent, began, 'connection_retry')
                delay = connection_retry_delay(connection_failures, s.id)
                self._wait(s, f'Local tool connection unavailable; retry {connection_failures} in {delay}s. '+('The CLI session did not complete its handshake.' if s.tool_handshake_failures else 'No model request started.'),
                           time.time()+delay, 'This helper reconnects automatically; saved work is retained.')
                continue
            except Fatal as e:  # needs the user first: retrying can't help
                if agents.get(s.kind).fatal(str(e)):
                    s.configuration_error = True
                    session_followups.configuration_error(self, s, str(e))
                s.push("error", str(e))
                self._session_end(s, row, agent, began, "paused")
                s.error = str(e)
                self._pause(s, str(e), 'Choose another model in Add agents; this configuration cannot recover by retrying.' if s.configuration_error else '')
                break
            except Exception as e:  # keep the runner alive; show what happened
                log.exception("helper %s failed", s.agent_name)
                s.error = f"{type(e).__name__}: {e}"
                s.push("error", s.error)
                ok = False
            if s.state == "paused" and s.stop.is_set():
                self._session_end(s, row, agent, began, "paused")
                break
            from .tool_connections import failure as connection_failure_report
            if ok and not s.stop.is_set() and (transport := connection_failure_report(s,self.net)):
                connection_failures += 1
                s.error=transport
                s.push('error',transport)
                transport_failures += 1
                self._session_end(s,row,agent,began,'connection_retry' if transport_failures == 1 else 'paused')
                if transport_failures > 1:
                    self._pause(s,'The CLI repeatedly reported local tool connection failures. Automatic model retries paused; saved work is retained.',
                                'Review MCP startup diagnostics and restart this helper when the connection is available.')
                    break
                delay=connection_retry_delay(connection_failures, s.id)
                self._wait(s,transport,time.time()+delay,'Local tool connection retry; saved work remains available.')
                continue
            if ok and not s.stop.is_set() and not s.limited and not s.throttled and not s.auth_failed:
                session_followups.clear_limit(self,s)
                from .session_recovery import completed
                completed(s, self.net)
                self._save(s)
            connection_failures = transport_failures = 0
            compiled = self._progress(agent.id, project=s.slug) - before
            investigation = session_followups.investigation_outcome(self.net, agent, began, project=s.slug) if compiled == 0 else None
            if task == 'boundary' and boundary_investigations.reported(self.net,s):
                ok = True
                investigation = 'Boundary recommendation submitted'
            if task=="assets" and asset_agents.progress(self.net,s.slug,agent.id)>asset_before:
                investigation="Asset findings or unsuccessful approaches saved for review"
            followup = not s.options.get("focus_id") and task not in {"boundary","assets"} and ok and not s.rotated and not investigation and session_followups.premature(self, s, agent, compiled)
            if compiled >= 2:
                s.continuation_attempts = 0
            if followup:
                s.continuation_attempts += 1
                s.continuation_note = session_followups.CONTINUATION
                s.push('info', 'Session ended early; continuing once with explicit compilation guidance.')
            # polishing a global is progress when it names one or releases one with notes (global_polish.release)
            readable_progress = task in ('readable', 'globals', 'filing') and self.net.project_store(s.slug).one('SELECT COUNT(*) AS n FROM events WHERE agent_id=?',agent.id)['n'] > activity_before
            work_remains = task != "boundary" and self._left(s.slug,task) > 0
            runner_down = (self.net.readability.blocked_reason(s.slug) if task == 'readable' and ok and work_remains
                           and compiled == 0 and not s.stop.is_set() and not s.rotated else "")
            no_progress = (task not in {'boundary', 'readable'} and not (task in ('globals', 'filing') and readable_progress)
                           and ok and not investigation
                           and work_remains and not s.stop.is_set() and not s.rotated and compiled == 0
                           and not (s.limited or s.throttled or s.auth_failed or s.signed_out))
            if getattr(self.net, '_progress_disturbed', {}).pop(agent.id, 0):
                no_progress = False  # saves and rechecks kept its tools from working: not a reason to pause it
            no_progress_sessions = no_progress_sessions + 1 if no_progress else 0
            if ok and not investigation and not followup and not readable_progress and not runner_down and work_remains and not s.stop.is_set() and not s.rotated and compiled == 0:
                s.error = "The discovery session ended without a structured finding or unsuccessful approach." if task=="assets" else "the session ended without compiling anything (its messages are in its details)"
                s.push("error", s.error)
                ok = False
            if task == 'boundary' and ok and not boundary_investigations.reported(self.net,s):
                s.error = 'The agent ended without a structured boundary recommendation. Read its transcript or start another investigation.'
                ok = False
            if investigation and ok:
                s.push("info", investigation+"; no compilation was needed for this report.")
            self._session_end(s, row, agent, began, "investigated" if task == "boundary" and investigation else "stopped" if s.stop.is_set() else "rotated" if s.rotated else "early_finish" if followup else "investigated" if ok and investigation else "ok" if ok else
                              "limit" if s.limited else "signin" if s.auth_failed else "failed")
            if no_progress_sessions >= session_followups.NO_PROGRESS_SESSIONS:
                self._pause(s, f'{no_progress_sessions} consecutive sessions ended without a build or investigation. Automatic retries paused.',
                            'Review recent tool errors or choose another model, then press Start. Saved sources and handoffs are retained.')
                break
            if task == 'boundary' and ok:
                self._finish(s, 'Boundary recommendation saved; review it in Review function boundaries.')
                break
            if task == 'boundary' and not ok and not (s.limited or s.throttled or s.auth_failed):
                self._pause(s, s.error or 'Boundary investigation failed. Review the transcript before retrying.')
                break
            if s.stop.is_set():
                break
            if s.context_budget and s.context_budget.waiting:
                (why, todo), delay = self._selection_wait(s, agent)
                self._wait(s, why, time.time()+delay, todo)
                continue
            if s.signed_out:
                self._pause(s, s.error, kind.signin_for(s.options))
                break
            if s.auth_failed:  # not a failure of the helper's: tried again a few times, then a new sign-in
                s.auth_failed, auths = False, auths + 1
                if auths >= AUTH_RETRIES:
                    self._pause(s, f"{kind.name} needs you to sign in again: its sign-in failed {auths} times in a "
                                   f"row ({s.error})", kind.signin_for(s.options))
                    break
                s.restarts += 1
                self._wait(s, f"{kind.name}'s sign-in failed ({s.error}); trying again, and if it keeps failing "
                              "this helper will ask you to sign in again", time.time() + AUTH_WAIT * 2 ** (auths - 1),
                           kind.signin_for(s.options))
                continue
            auths = 0
            if s.limited:  # the plan's allowance is used up for now: it resets, so wait as long as it takes
                limits += 1
                until = s.limit_until or time.time() + min(LIMIT_WAIT_LONGEST, LIMIT_WAIT_FIRST * 2 ** (limits - 1))
                until = session_followups.remember_limit(self, s, until + LIMIT_RESET_MARGIN)
                s.cooldown_observed = until
                s.limited, s.limit_until = False, None
                s.restarts += 1
                self._wait(s, f"{kind.name}'s usage limit is reached", until + session_followups.stagger(s),
                           "it resets by itself; this helper carries on then", wall_clock=True)
                continue
            if s.throttled and throttles < THROTTLES_IN_A_ROW:  # the provider's limit, not the agent's failure
                s.throttled, throttles = False, throttles + 1
                capacity = bool(PROVIDER_CAPACITY.search(s.error))
                self._wait(s, "The model provider has no capacity available; retrying after backoff." if capacity
                           else "the model's provider says too many requests at once", time.time() + THROTTLE_WAIT,
                           "Provider availability must recover; this is not a local tool connection failure." if capacity
                           else "fewer agents at once on this account would wait less")
                continue
            throttles = 0
            if ok and runner_down and not readable_progress:  # nothing could be handed out: not a failure, so no pause
                self._wait(s, f"polishing's compiler can't run right now: {runner_down}", time.time() + RUNNER_WAIT,
                           "this helper carries on by itself once the compiler can run")
                continue
            if ok:
                failures = fast = limits = 0
                self._set(s, "waiting", "Session ended early; continuing with compilation guidance." if followup else "Session completed; helper is continuing. The next session starts in a moment.")
                s.stop.wait(SESSION_GAP)
                continue
            failures += 1
            fast = fast + 1 if time.time() - began < FAST_FAILURE else 0
            if fast >= FAST_FAILURES_TO_PAUSE:
                hint = kind.signin_for(s.options) if _SIGNIN.search(s.error) else ""  # not after every failure: it misleads
                self._pause(s, f"it failed {fast} times in a row, each soon after it started: {s.error}", hint)
                break
            s.restarts += 1
            self._wait(s, f"starting again after an error: {s.error}",
                       time.time() + min(BACKOFF_LONGEST, BACKOFF_FIRST * 2 ** (failures - 1)))
        s.proc = None
        self._save(s)
        self._release(s, agent)

    def _build_problem(self, slug: str) -> str | None:
        """Before each session: why the project can't build here, after its setup ran again (ForkEngine.preflight),
        or None. Helpers spent their compiles on a build.ninja pointing at another home's python, then quit."""
        try:
            if not self.net.fork_slug(slug):
                return None
            return self.net.forks.preflight(slug, log=lambda m: log.info("%s", m))
        except Exception:  # the check itself failing mustn't stop the helpers
            log.exception("pre-flight of %s failed", slug)
            return None

    def _release(self, s: Session, agent=None) -> None:
        """Free the function a helper holds (in a room, the host holds the real claim). A stop may happen before its
        runner notices, so recover the helper's identity to tell the host too."""
        if self._down:return  # shutdown releases all helper claims in one pass per database
        if agent is None:
            row = self.net.store.one("SELECT id, name, owner, trusted FROM agents WHERE name=?", s.agent_name)
            if row is None:
                return
            agent = network.Agent(row["id"], row["name"], row["owner"], bool(row["trusted"]))
        if s.options.get("task")=="assets":
            from .asset_agents import release
            release(self.net,s,agent)
            return
        agent_id = agent.id
        held = self.net.project_store(s.slug).one("SELECT f.name FROM claims c JOIN functions f ON f.id=c.function_id WHERE c.agent_id=?",
                                  agent_id)
        link = self.net.links.get(s.slug)
        if held and link is not None:
            try:
                link.call("/collab/release", agent, function=held["name"], notes="")
            except Exception:  # the host lets the claim expire
                pass
        # its claims go now, with a note, rather than when their lease runs out; and its next run starts afresh
        self.net.release_stopped([agent_id], project=s.slug)

    def _session_begin(self, s: Session) -> int:
        from .prompt_settings import effective
        s.prompt_config = effective(self.net, s.options)
        s.startup_context = None
        s.usage = _fresh_usage()
        self.transcripts.for_project(s.slug)
        with self.net.store.tx() as db:
            db.execute('INSERT OR IGNORE INTO settings VALUES(?,?)', ('helper-name:'+s.agent_name,'1'))
        with self.net.project_store(s.slug).tx() as db:
            row = db.execute("INSERT INTO helper_sessions(helper_id, project, kind, model, agent, started_at, task, account_id, account_name) "
                              "VALUES(?,?,?,?,?,?,?,?,?)", (s.id, s.slug, s.kind, s.model or agents.get(s.kind).config_model() or "",
                                                      s.agent_name, time.time(), s.options.get("task") or "",
                                                      s.options.get("account_id") or "", s.options.get("account_name") or "")).lastrowid
        from .session_efficiency import context
        snapshot=context(self.net,s.slug,s.options)
        with self.net.project_store(s.slug).tx() as db:
            db.execute('INSERT OR REPLACE INTO settings VALUES(?,?)',('session-efficiency:'+str(row),json.dumps(snapshot)))
        s.session_id = row
        from .session_budget import start
        agent_row=self.net.store.one('SELECT id FROM agents WHERE name=?',s.agent_name)
        s.context_budget=start(self.net,agent_row['id'],s.slug,s.options) if agent_row else None
        s.rotated=False
        s.record = lambda kind, value: self.transcripts.append(
            row, kind, value, (s.options.get('api_key'),), helper=s.id, project=s.slug, buffered=True)
        return row

    def record_agent(self, agent, slug, kind, value):
        for session in list(self.sessions.values()):
            if session.agent_name == agent.name and session.slug == slug and session.record:
                session.record(kind, value)
                if kind == "tool_response":
                    self._pause_for_missing_compiler(session, value)
                break

    def _pause_for_missing_compiler(self, session, response):
        # These tools use the assigned compiler. A diagnostic tool may deliberately
        # probe an uninstalled alternative while the ordinary judge is usable.
        if response.get("name") not in {
            "compile_and_diff", "compile_patch", "compile_variants",
            "compile_family", "try_local_repairs", "make_readable", "polish_function",
        }:
            return
        error = response.get("error") or (response.get("content") or "").removeprefix("error: ")
        if not re.fullmatch(
            r"toolchain '[\w.+-]+' is not installed: install it in decompdecomp, under Compilers & tools",
            error.strip(),
        ):
            return
        with self._lock:
            if session.state != "working" or session.stop.is_set():
                return
            session.stop.set()
            session.error = error
            self._pause(session, error, "Install the compiler, then press Start on this helper.")
            if session.proc is not None:
                _terminate(session.proc)

    def send_user_message(self, slug: str, helper_id: int | str, text: str) -> dict:
        """Queue a user message for a helper and record it in the transcript immediately."""
        body = (text or "").strip()
        if not body:
            raise NetworkError("Enter a message to send.")
        if len(body) > 20000:
            raise NetworkError("Message is too long (maximum 20,000 characters).")
        sid = str(helper_id)
        with self._lock:
            live = self.sessions.get(sid)
            if live is not None and live.slug != slug:
                live = None
            row = self.net.store.one("SELECT id, project, state, label, kind, model FROM helpers WHERE id=? AND project=?",
                                     sid, slug)
            if live is None and row is None:
                raise NetworkError("Helper not found for this project.")
            now = time.time()
            with self.net.store.tx() as db:
                db.execute(
                    "INSERT INTO helper_user_messages(helper_id, project, created_at, text, delivered_at) VALUES(?,?,?,?,NULL)",
                    (sid, slug, now, body),
                )
                pending = db.execute(
                    "SELECT COUNT(*) FROM helper_user_messages WHERE helper_id=? AND project=? AND delivered_at IS NULL",
                    (sid, slug),
                ).fetchone()[0]
            self._pending_user_helpers.add((slug, sid))
            state = live.state if live is not None else (row["state"] if row else "stopped")
            if live is not None and live.record:
                live.push("user_message", body)
            else:
                store = self.net.project_store(slug)
                latest = store.one(
                    "SELECT id FROM helper_sessions WHERE project=? AND helper_id=? ORDER BY id DESC LIMIT 1",
                    slug, int(sid) if sid.isdigit() else sid,
                )
                if latest:
                    self.transcripts.append(latest["id"], "user_message", body, helper=sid, project=slug, buffered=False)
        return {
            "ok": True,
            "helper": sid,
            "state": state,
            "delivery": "live" if state == "working" else "queued",
            "pending": pending,
            "created_at": now,
            "text": body,
        }

    def pending_user_message_count(self, slug: str, helper_id: int | str) -> int:
        sid = str(helper_id)
        pending_set = getattr(self, "_pending_user_helpers", None)
        if not pending_set or (slug, sid) not in pending_set:
            return 0
        row = self.net.store.one(
            "SELECT COUNT(*) AS n FROM helper_user_messages WHERE helper_id=? AND project=? AND delivered_at IS NULL",
            sid, slug,
        )
        count = int(row["n"]) if row else 0
        if not count:
            pending_set.discard((slug, sid))
        return count

    def consume_user_messages(self, slug: str, helper_id: int | str) -> list[str]:
        """Atomically pop all undelivered user messages for a helper."""
        sid = str(helper_id)
        pending_set = getattr(self, "_pending_user_helpers", None)
        if not pending_set or (slug, sid) not in pending_set:
            return []
        with self._lock:
            if (slug, sid) not in pending_set:
                return []
            with self.net.store.tx() as db:
                rows = db.execute(
                    "SELECT id, text FROM helper_user_messages WHERE helper_id=? AND project=? AND delivered_at IS NULL ORDER BY id",
                    (sid, slug),
                ).fetchall()
                if rows:
                    now = time.time()
                    ids = [r[0] for r in rows]
                    db.executemany("UPDATE helper_user_messages SET delivered_at=? WHERE id=?",
                                   [(now, mid) for mid in ids])
            pending_set.discard((slug, sid))
            return [str(r[1]) for r in rows]

    def deliver_user_messages(self, agent, slug: str) -> list[str]:
        """Deliver queued user messages to a CLI helper on its next MCP tool call."""
        for session in list(self.sessions.values()):
            if session.agent_name == agent.name and session.slug == slug:
                return self.consume_user_messages(slug, session.id)
        return []

    def transcript(self, slug, helper, session=0, after=0, before=0, whole=False):
        result = self.transcripts.read(slug, helper, session, after, before, whole=whole)
        sid = str(helper)
        live_helper = self.sessions.get(sid)
        if live_helper is not None and live_helper.slug != slug:
            live_helper = None
        for live in list(self.sessions.values()):
            if result['session'] and live.slug == slug and live.session_id == result['session']['id'] and live.record:
                for key in TOKEN_KINDS:
                    result['session'][key + '_tokens'] = live.usage[key]
                result['session']['usd'] = live.usage['usd']
                result['session']['tokens'] = live.usage['tokens']
                result['session']['usage_coverage'] = live.usage.get('coverage','unknown')
        if result.get('session'):
            from .session_efficiency import for_sessions
            result['efficiency']=for_sessions(self.net,[result['session']],project=slug) if result['session']['ended_at'] else []
        helper_row = None if live_helper is not None else self.net.store.one(
            "SELECT state, label, kind, model FROM helpers WHERE id=? AND project=?", sid, slug)
        result['helper_state'] = live_helper.state if live_helper is not None else (helper_row['state'] if helper_row else '')
        result['helper_label'] = live_helper.label if live_helper is not None else (helper_row['label'] if helper_row else '')
        result['helper_kind'] = live_helper.kind if live_helper is not None else (helper_row['kind'] if helper_row else '')
        result['helper_model'] = live_helper.model if live_helper is not None else (helper_row['model'] if helper_row else '')
        result['pending_messages'] = self.pending_user_message_count(slug, sid)
        return result

    def _session_end(self, s: Session, row: int, agent, began: float, outcome: str) -> None:
        """What a session did and spent, on its row: to compare models on cost per match."""
        compiles = self.net.project_store(s.slug).one("SELECT COUNT(*) AS n FROM attempts WHERE agent_id=? AND created_at>=?",
                                      agent.id, began)["n"]
        matches = self.net.project_store(s.slug).one("SELECT COUNT(*) AS n FROM events WHERE agent_id=? AND kind='match' AND "
                                     "created_at>=?", agent.id, began)["n"]
        from .session_handoffs import capture
        handoff = capture(self.net, agent, s.slug, began, session=row)
        if s.record:
            s.record('handoff', handoff)
        u = s.usage
        with self.net.project_store(s.slug).tx() as db:
            db.execute("UPDATE helper_sessions SET ended_at=?, outcome=?, usd=?, input_tokens=?, output_tokens=?, "
                       "cache_read_tokens=?, cache_write_tokens=?, tokens=?, turns=?, tool_calls=?, compiles=?, "
                       "matches=? WHERE id=?", (time.time(), outcome, u["usd"], u["input"], u["output"],
                                                u["cache_read"], u["cache_write"], u["tokens"], u["turns"],
                                                u["tool_calls"], compiles, matches, row))
        with self.net.project_store(s.slug).tx() as db:
            db.execute('UPDATE helper_sessions SET usage_coverage=? WHERE id=?', (s.usage.get('coverage','unknown'),row))
        from .session_efficiency import finish
        finish(self.net,agent,s.slug,row,began)
        spent = f", ${u['usd']:.2f}" if u["usd"] else f", {u['tokens'] // 1000}k tokens" if u["tokens"] else ""
        ending = 'ended early; helper continues with compilation guidance' if outcome == 'early_finish' else 'completed; boundary investigation finished' if s.options.get('task') == 'boundary' and outcome == 'investigated' else 'completed; helper continues' if outcome in ('ok', 'rotated', 'investigated') and not s.stop.is_set() else 'ended ('+outcome+')'
        s.push("info", f"session {s.runs} {ending}: {u['tool_calls']} tool calls, {compiles} compiles, {matches} "
                       f"matched{spent}")
        self._save(s)
        from .. import agent_notes
        with self.net.project_store(s.slug).tx() as db:
            agent_notes.finish(db, row)
        s.record = None
        self.transcripts.for_project(s.slug).finish(row, s.id)

    @agent_startup.current_projects
    def prepare_session(self, s: Session, agent=None, *, token=None) -> None:
        """Preload facts and one ordinary claim, once; previews never claim work."""
        if s.startup_context is not None:
            return
        if s.options.get("task")=="assets":
            s.startup_context="First call project_info(detail=false), then claim_asset_region. No function has been claimed."
            return
        if s.options.get('task') == 'boundary':
            s.startup_context = 'First check project_info(detail=false), then get_boundary_evidence. No function has been claimed.'
            return
        if agent is None:
            agent = self.net.authenticate(token)
        from . import automatic_assignment
        automatic = automatic_assignment.configured(s.options)
        focused = bool(s.options.get('focus_id'))
        if not focused and (agent.id, s.slug) in getattr(self.net, '_pending_tool_handshakes', set()):
            if automatic:
                s.startup_context = 'First call project_info(detail=false) to confirm the tool connection and get your assigned function.'
                return
            s.startup_context = 'Connection check required: first call project_info(detail=false). Then claim_function to receive your function. No new claim has been handed over by this startup.'
            return
        facts = tools._project_info(self.net, s.slug, detail=False).split('Next:')[0][:STARTUP_FACTS_CHARS]
        parts = ['App-provided startup context (already fetched; no project_info call needed):', facts]
        # Only a matching session gets a function claimed for it: the other tasks claim their own work (a port-fix
        # helper given claim_function's answer found nothing to match on a finished game and waited forever).
        if s.options.get('task') not in NOT_MATCHING:
            # A fresh provider session has no copy of a previous session's brief/C.
            getattr(self.net, '_claim_packets', {}).pop((agent.id, s.slug), None)
            packet = tools._claim(self.net, agent, s.slug, '', '', count=1)
            if focused and packet.startswith(('Nothing to claim', 'Nothing left to claim', 'Work availability:')):
                raise StartupMetadataPending('Waiting for the assigned function before starting the model.')
            if len(packet) > STARTUP_BRIEF_CHARS:
                packet = packet[:STARTUP_BRIEF_CHARS].rsplit('\n', 1)[0] + '\n[Startup brief abbreviated. Read get_function(section=brief) or get_candidate for omitted evidence before editing.]'
            if automatic or focused:
                parts += ['Start with the assigned function below.', packet]
            else:
                parts += ['The app already called claim_function(count=1) for you. Start with the brief below. '
                          'Do not claim again before working on or releasing this function. '
                          'If no function was available, do not invent one; end the session.', packet]
        s.startup_context = '\n\n'.join(parts)

    def prompt(self, s: Session) -> str:
        text = self._build_prompt(s)
        if not agents.get(s.kind).uses_endpoints and (pending := self.consume_user_messages(s.slug, s.id)):
            text += "\n\nMessages from the user (read and follow these first):\n" + "\n\n".join(pending)
        return text

    def _build_prompt(self, s: Session) -> str:
        from . import automatic_assignment, focused_agents
        from .session_handoffs import previous
        if s.options.get("task")=="assets":
            from .asset_agents import prompt
            return prompt(s)+"\nUser project instructions: "+self.net.instructions(s.slug)
        if s.options.get('task') == 'boundary':
            from .boundary_investigations import prompt
            return prompt(s)
        if s.options.get('task') == 'data':
            from .data_agents import prompt
            return prompt(self.net, s) + ('\n\n' + s.startup_context if s.startup_context else '')
        if s.options.get('task') == 'port':
            from .port_agents import prompt
            return prompt(self.net, s) + ('\n\n' + s.startup_context if s.startup_context else '')
        if s.options.get('task') == 'boot':
            from .dev_boot_agents import prompt
            return prompt(self.net, s) + ('\n\n' + s.startup_context if s.startup_context else '')
        if s.options.get('task') == 'globals':
            from .global_polish import prompt
            return prompt(self.net, s) + ('\n\n' + s.startup_context if s.startup_context else '')
        if s.options.get('task') == 'filing':
            from .filing_agents import prompt
            return prompt(self.net, s) + ('\n\n' + s.startup_context if s.startup_context else '')
        if s.options.get('task') == 'playthrough':
            from .playthrough_agents import prompt
            return prompt(self.net, s) + ('\n\n' + s.startup_context if s.startup_context else '')
        # What stays the same from one session of the project to the next comes first, and what changes (the last
        # session's handoff, held work, the claimed function's brief) after it: providers cache a prompt's longest
        # unchanged start, so the guides line, the owner's order and instructions and the shared knowledge are read
        # from the cache by every later session, rather than sent again behind a handoff that differs each time.
        text = focused_agents.prompt(s) if s.options.get('focus_id') else self._prompt(s)
        # Keep detailed guides on demand; the work prompt already teaches the matching loop.
        ov = agent_startup.project_facts(self.net, s.slug)
        text += "\nGuides to load when needed:\n\n" + tools.up_front(
            ov.get("platform") or "", ov.get("kind") or "", (ov.get("compiler") or {}).get("toolchain", ""))
        if automatic_assignment.configured(s.options):
            text = automatic_assignment.INSTRUCTIONS + "\n\n" + text.replace("release_function", automatic_assignment.RELEASE)
        elif not s.options.get('focus_id') and (order := self.net.claim_order(s.slug)):
            text += (f"\nThe project's owner chose the order helpers take functions in: {network.CLAIM_ORDERS[order]}. "
                     "claim_function without a function follows it; one you name still comes.\n")
        if (wish := self.net.instructions(s.slug)):
            text += f"\nThe user's instructions for this project (they come first):\n{wish}\n"
        knowledge_agent = self.net.store.one('SELECT id,name,owner,trusted FROM agents WHERE name=?',s.agent_name)
        knowledge_agent = network.Agent(knowledge_agent['id'],knowledge_agent['name'],knowledge_agent['owner'],bool(knowledge_agent['trusted'])) if knowledge_agent else None
        if (known := self.net.knowledge.for_prompt(s.slug, knowledge_agent)):
            text += f"\n{known}\n"
        text += previous(self.net, s.id, s.slug)
        if s.continuation_note:
            text += '\n\nSession continuation guidance:\n' + s.continuation_note
            s.continuation_note = ""
        if s.options.get('task') != 'readable':
            from . import agent_tokens, local_experiments
            row = self.net.store.one('SELECT id,name,owner,trusted FROM agents WHERE name=?',s.agent_name)
            agent = network.Agent(row['id'],row['name'],row['owner'],bool(row['trusted'])) if row else None
            if agent:
                held = self.net.project_store(s.slug).all('SELECT f.* FROM functions f JOIN claims c ON c.function_id=f.id '
                                          'JOIN projects p ON p.id=f.project_id WHERE c.agent_id=? AND p.slug=? LIMIT 6',agent.id,s.slug)
                for fn in held:
                    source,revision = agent_tokens.candidate(self.net,agent,s.slug,fn['name'])
                    text += '\n'+fn['name']+': '+local_experiments.summary(self.net,agent,s.slug,fn,source,revision)
        if s.startup_context:
            text += '\n\n' + s.startup_context
        return text

    def _prompt(self, s: Session) -> str:
        from types import SimpleNamespace

        from .prompt_settings import for_session
        from .tool_policy import visible
        templates = for_session(self.net, s)

        def offers(fork: bool, console, **kw) -> set[str]:
            """The tools this helper gets: its console's, less those Agents & models turned off, so the prompt
            never points it at a tool its calls would be refused (#256)."""
            row = self.net.store.one("SELECT id FROM agents WHERE name=?", s.agent_name)
            helper = SimpleNamespace(id=row["id"] if row else None, name=s.agent_name)
            return set(visible(self.net, s.slug, tools.tool_names(fork, console, **kw), helper))
        ov = agent_startup.project_facts(self.net, s.slug)
        count = s.options.get("per_session", PER_SESSION)
        if s.options.get("task") == "readable":  # (in either mode: the step that differs is the mode's)
            return templates['initial_readable'].format(title=ov["title"], count=count, names=tools.READABLE_FORK
                                                if ov.get("kind") == "fork" else tools.READABLE_ROM)
        console = consoles.get(ov.get("platform"))
        scratch = ov.get("origin") == "scratch"
        if ov.get("kind") == "fork":
            guides = ["fork", "objdiff", *console.guides]
            platform = ov.get("platform_name") or "its platform"
            what = tools.FORK_SCRATCH if scratch else tools.FORK_PUBLIC
            text = templates['initial_project'].format(title=ov["title"], what=what.format(platform=platform),
                                            count=count, budget=network.stall_budget_text(),
                                            guides=", ".join(f'guide("{g}")' for g in guides))
            if "join_functions" in offers(True, console, scratch=scratch):
                text = text.replace("\nRules:", "\n" + tools.FORK_JOIN + "\n\nRules:", 1)
            return text
        guide = console.up_front_guide((ov.get("compiler") or {}).get("toolchain", ""))
        text = templates['initial_rom'].format(title=ov["title"], count=count, budget=network.stall_budget_text(),
                                        compiler_guide=guide)
        offered = offers(False, console)
        # (a ROM prompt may already name a join its engine offers, as #192's does: don't say it twice)
        extra = [block for tool, block in (("join_functions", tools.ROM_JOIN),
                                           ("guess_struct", tools.WORK_STRUCTS),
                                           ("report_boundary", tools.WORK_BOUNDARY))
                 if tool in offered and (tool != "join_functions" or "join_functions" not in text)]
        if extra:
            text = text.replace("\nWrite plausible original code", "\n" + "\n\n".join(extra)
                                + "\n\nWrite plausible original code", 1)
        return text

    def _command(self, s: Session, token: str, workdir: Path) -> tuple[list[str], dict, str | None]:
        """The agent's command line, environment and what goes in on stdin (the prompt; None when its prompt went in
        a file). Each helper connects only to this app's own MCP server, with its own token."""
        k = agents.get(s.kind)
        options = self.options_now(s.kind, dict(s.options))
        if options is None:
            raise Fatal("Its account or API endpoint was removed. Start a new helper and choose another one.")
        s.options = options
        exe = _which(k.command)
        if not exe:
            raise RuntimeError(f"{k.name} is not installed")
        # zcode has no stdin prompt: its session command attaches a file, and this writes the prompt into it. Every
        # other agent leaves prompt_file at None and keeps getting the prompt on stdin. Written before the command:
        # a prompt zcode cannot attach fails the session before its settings file exists, and pauses the helper
        # instead of retrying a prompt only the user can shorten.
        persistent_conv = bool((s.options.get('focus_id') or s.options.get('compact_context')) and s.options.get('focus_conversation') and k.focus_resume)
        if s.options.get('focus_id') and persistent_conv:
            from .focused_agents import prompt as focus_prompt
            prompt = focus_prompt(s) + '\nContinue from your existing context; retrieve current saved C if needed.'
        elif s.options.get('compact_context') and persistent_conv:
            prompt = 'Continue from your existing conversation context. Call get_playthrough() if you need to refresh saved milestones, notes, or scripts.'
        else:
            prompt = self.prompt(s)
        from .session_recovery import handoff
        prompt += handoff(s)
        if s.options.get('resume_conversation') and k.focus_resume:
            prompt += '\nResume this conversation after interruption. Continue from saved context, checking current state first.\n'
        if pending := self.consume_user_messages(s.slug, s.id):
            prompt += "\n\nMessages from the user (read and follow these first):\n" + "\n\n".join(pending)
        if s.tool_handshake_required:
            prompt += '\nFirst call project_info(detail=false) to confirm tools in this CLI session, before editing. If unavailable, end immediately and report the connection failure. The app will retry once.'
        try:
            prompt_file = k.prompt_file(workdir, prompt)
        except ValueError as e:
            raise Fatal(str(e)) from e
        conv_id = s.options.get('focus_conversation') if (s.options.get('focus_id') or s.options.get('compact_context')) else s.options.get('resume_conversation')
        cmd, more = (k.focused_session_command(exe, workdir, self.mcp_url, token, s.model, conv_id)
                     if k.focus_resume or s.options.get('focus_id') or s.options.get('compact_context')
                     else k.session_command(exe, workdir, self.mcp_url, token, s.model))
        cmd = k.launch_command(agents.cli_argv(cmd))
        # PWD too: opencode 2 works in $PWD, not the folder it starts in, and the app's PWD was the user's home, so
        # Mario Kart 64's helpers worked there without their folder's settings: no tools, and a free shell
        env = dict(os.environ, PWD=str(workdir), **{HELPER_ENV: str(self.home)}, **more)
        try:
            env = k.session_environment(s.options, env)
        except ValueError as e:
            raise Fatal(str(e)) from e
        return cmd, env, None if prompt_file is not None else k.stdin(prompt)

    def _preflight_tools(self, token: str, *, session=None) -> bool:
        # Capacity is a local queue, never a connection failure or a new session.
        if session is not None:
            agent_startup.stage(session, "Waiting for local tool connection slot")
        while not self._tool_startup_slots.acquire(timeout=.1):
            if (session is not None and session.stop.is_set()) or getattr(self, '_down', False):
                return False
        try:
            if (session is not None and session.stop.is_set()) or getattr(self, '_down', False):
                return False
            if session is not None:
                agent_startup.stage(session, "Checking local tool connection")
            self._probe_tools(token)
            return True
        finally:
            self._tool_startup_slots.release()

    def _probe_tools(self, token: str) -> None:
        """Check local authenticated wiring, without building project facts or making a model request."""
        phase = 'local authentication'
        began = time.monotonic()
        async def check():
            nonlocal phase
            from mcp import ClientSession
            from mcp.client.streamable_http import streamable_http_client
            from mcp.shared._httpx_utils import create_mcp_http_client

            phase = 'opening MCP transport'
            async with create_mcp_http_client(headers={"Authorization": f"Bearer {token}", "X-Decomp-Connection-Check":"1"}) as http:
                async with streamable_http_client(self.mcp_url, http_client=http) as streams:
                    async with ClientSession(*streams[:2]) as client:
                        phase = 'initializing MCP'
                        await client.initialize()
                        phase = 'listing tools'
                        tools = await client.list_tools()
                        names = {tool.name for tool in tools.tools}
                        from .tool_policy import connection_required
                        missing = connection_required(self.net, agent) - names
                        if missing:
                            raise Fatal('The decomp MCP server is missing required tools: '+', '.join(sorted(missing))+'. Review tool settings before restarting this helper.')
                        phase = 'authenticated project check'
                        result = await client.call_tool('project_info', {'detail': False})
                        if result.is_error:
                            message = ' '.join(getattr(block, 'text', '') for block in getattr(result, 'content', ()))
                            raise Fatal('Authenticated tool check rejected: '+(message[:400] or 'project access was denied'))
                        phase = 'closing MCP transport'
        try:
            agent = self.net.authenticate(token)
        except NetworkError as error:
            raise Fatal('Local helper authentication failed: '+connection_failure(error, token)+'. No model request was started.') from error
        try:
            asyncio.run(asyncio.wait_for(check(), timeout=15))
        except Exception as error:
            detail = f'Tool connection check failed during {phase} after {time.monotonic()-began:.1f}s: '+connection_failure(error, token)
            # Context-manager cleanup can wrap permanent errors inside an exception group.
            def permanent(exc):
                return (isinstance(exc, Fatal) or getattr(getattr(exc, 'response', None), 'status_code', None) in (401,403,404)
                        or any(permanent(child) for child in getattr(exc, 'exceptions', ())))
            if permanent(error):
                raise Fatal(detail+'. No model request was started.') from error
            raise ToolConnectionUnavailable(detail+'. No model request was started; reconnecting automatically.') from error

    @agent_startup.current_projects
    def _run_cli(self, s: Session, token: str, workdir: Path) -> bool:
        try:
            k = agents.get(s.kind)
            if why := k.validate_model(s.model):
                raise Fatal(why)
            if self._preflight_tools(token, session=s) is False:
                return True
            if s.context_budget and s.context_budget.waiting:
                s.rotated = True
                s.push('info','No eligible work; waiting without starting a model request.')
                return True
            agent = self.net.authenticate(token)
            # Availability may change after the runner's selection check while local
            # connection setup is in progress. Do not launch a paid handshake for an
            # empty queue; retained claims and explicitly targeted tasks still run.
            if not s.options.get('focus_id') and s.options.get('task') not in NOT_MATCHING:
                counts = self.net.selection_counts(s.slug, agent)
                if not counts['available'] and not self.net.project_store(s.slug).one(
                        'SELECT 1 FROM claims WHERE agent_id=?', agent.id):
                    if s.context_budget:s.context_budget.waiting = True
                    s.rotated = True
                    s.push('info', 'No eligible work after the connection check; waiting without a model request.')
                    return True
            pending = self.net.__dict__.setdefault('_pending_tool_handshakes', set())
            # Selection was checked by the runner. The authenticated claim rechecks live availability.
            if s.options.get('task') not in NOT_MATCHING:
                pending.add((agent.id, s.slug))
                s.tool_handshake_required = True
            agent_startup.stage(s, "Preparing compact startup context")
            self.prepare_session(s, token=token)
            if s.context_budget and s.context_budget.waiting:
                s.rotated=True
                s.push('info','No eligible work; waiting without starting a model request.')
                return True
            agent_startup.stage(s, "Preparing agent CLI")
            cmd, env, prompt = self._command(s, token, workdir)
            cli_command = cmd
        except ReadPending as error:
            raise StartupMetadataPending('Shared startup metadata is still being prepared.') from error
        if s.rotated:return True
        if s.record:
            previous = s.record
            s.record = lambda kind, value: previous(kind, (value if isinstance(value, str) else
                                                          json.dumps(value, ensure_ascii=False, indent=2))
                                                   .replace(token, '[redacted]'))
            s.record('prompt', prompt)
            s.record('instructions', self.app_instructions(s))
        agent_startup.stage(s, "")
        s.push("info", f"session {s.runs}: {k.name} started")
        if os.name == "nt":
            import sys

            cmd = [sys.executable, "-I", str(Path(__file__).with_name("winhelper.py")), *cmd]
        # its own session and process group: stopping it ends everything it started
        if self._down or s.stop.is_set():return False
        try:
            proc = subprocess.Popen(cmd, cwd=workdir, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace", bufsize=1,
                                start_new_session=True, creationflags=NO_WINDOW)
        except OSError as error:
            from ..spawn_diagnostics import record
            record(error, 'agent')
            raise
        if os.name == "nt":
            from ..winprocess import Job

            try:
                job = Job(proc)
            except OSError:
                log.warning("couldn't assign helper %s to a Windows job; stopping it will use taskkill", proc.pid,
                            exc_info=True)
            else:
                with _jobs_lock:
                    _windows_jobs[proc.pid] = job

                def reap_job():
                    proc.wait()
                    _close_windows_job(proc.pid)
                threading.Thread(target=reap_job, daemon=True, name=f"job-{proc.pid}").start()
        s.proc, s.pid_start = proc, _proc_start(proc.pid)
        if self._down or s.stop.is_set():_terminate(proc)
        self._save(s)  # its process, should the app crash: the next start ends it
        errors: collections.deque = collections.deque(maxlen=20)

        def feed_prompt():
            try:
                _feed_stdin(proc, prompt)
            except OSError:  # it exited before reading (stderr says why)
                pass

        stream_rejected = threading.Event()
        stream_errors: list[str] = []
        from .provider_retries import Retries
        provider_retries = Retries()
        retry_failure = getattr(k, 'stderr_retry', None)
        connection_diagnostics: list[str] = []
        connection_diagnostic = getattr(k, 'stderr_connection', None)

        def drain_err():
            for line in proc.stderr:
                diagnostic = connection_diagnostic(line) if connection_diagnostic is not None else ''
                if diagnostic and diagnostic not in connection_diagnostics and len(connection_diagnostics) < 4:
                    connection_diagnostics.append(diagnostic)
                    s.push('info', 'CLI tool connection diagnostic: '+diagnostic)
                failure = k.stderr_failure(line, s.model)
                if not failure and retry_failure is not None:
                    failure = provider_retries.observe(retry_failure(line, s.model))
                if failure and not stream_rejected.is_set() and not s.stop.is_set():
                    stream_errors.append(failure)
                    stream_rejected.set()
                    errors.append(failure)
                    _terminate(proc)  # unblock stdout; normal limit handling keeps work and cooldowns
                text=k.clean_stderr(line).replace(token,'[redacted]')
                if text and (not errors or errors[-1] != text):
                    errors.append(text)
        threading.Thread(target=feed_prompt, daemon=True).start()
        stderr_thread = threading.Thread(target=drain_err, daemon=True)
        stderr_thread.start()
        saw_tool = False
        said: collections.deque = collections.deque(maxlen=20)
        spoke: collections.deque = collections.deque(maxlen=20)
        state: dict = {}
        last_error = refused = ""
        for line in proc.stdout:
            for kind, text in k.parse_line(line, state):
                if kind in ('text', 'think', 'tool'):
                    provider_retries.progress()
                if kind == "conversation":
                    from .session_recovery import conversation
                    if k.focus_resume and conversation(s, text):
                        self._save(s)
                    continue
                if kind == "usage":
                    self.account(s, json.loads(text))
                    continue
                if kind == "tool":
                    saw_tool = True
                    s.usage["tool_calls"] += 1
                # What the helper does (tool calls with their arguments, its thinking) isn't what the provider
                # said: a polishing helper writing "usage limit counter" into a global's description was read as
                # the account's usage limit, and its plain words as a sign-in failure.
                # The helper's own words (kind "text") are kept apart: when it did real work, its closing summary
                # ("stopped, as the session limit asked") is about its own task, not the provider's limit.
                if kind == 'text':
                    spoke.append(text)
                elif kind not in ('tool', 'think'):
                    said.append(text)
                if kind == "error":
                    last_error = text
                    refused = refused or (text if k.fatal(text) else "")
                s.push(kind, text)
            if not s.options.get('focus_id') and s.context_budget and s.context_budget.ready() and not s.stop.is_set():
                s.rotated=True
                s.push('info','No eligible work; ending this conversation so the app can wait without model requests.' if s.context_budget.waiting else 'Starting a fresh session to keep context small; saved work and claims are retained.')
            if s.stop.is_set() or s.rotated:
                reason = 'budget rotation' if s.rotated else 'stop request ('+str(s.stopped_by)+')'
                s.push('termination', 'App requested termination: '+reason)
                _terminate(proc)
                break
        code = proc.wait()
        s.push('termination', f'CLI exited: code={code}; stdout_tools_seen={str(saw_tool).lower()}; '
                             f'provider_finish={k.exit_reason(state)}.')
        _close_windows_job(proc.pid)
        # Fast failures may close stdout before the stderr reader receives the sign-in error.
        # Bound the wait in case a descendant inherited the pipe.
        stderr_thread.join(timeout=1)
        s.proc = None
        if s.stop.is_set() or s.rotated:
            return True
        said.extend(stream_errors)
        for failure in stream_errors:
            s.push('error', failure)
        # A provider's refusal arrives as an error or, from some CLIs, as the only words of a session that did
        # nothing: a session that called tools ran, so what it said is not a limit, a credit or a sign-in notice.
        everything = " ".join([*said, *([] if saw_tool else spoke), *errors])
        if (k.focus_resume and code and (s.options.get('resume_conversation') or s.options.get('focus_conversation'))
                and re.search(r'(?:no (?:session|conversation|thread) found|(?:session|conversation|thread).{0,100}(?:not found|does not exist|could not be found))', everything, re.I)):
            s.options.pop('resume_conversation', None)
            s.options.pop('focus_conversation', None)
            self._save(s)
            s.push('info','Saved CLI conversation is unavailable. Continuing with saved function handoff and current project state.')
            return False

        if code != 0 and not saw_tool and (startup := k.startup_failure('\n'.join([*errors,last_error]))):
            message=startup.replace(token,'[redacted]')
            s.push('error',message)
            raise ToolConnectionUnavailable(message+' Retrying the required connection before starting another model turn.')

        refused = refused or next((text for text in errors if k.fatal(text)), "")
        if refused:
            if hint := k.fatal_hint(refused, s.model, cli_command, env):
                refused += ' ' + hint
            raise Fatal(refused + " Review the agent settings and resolve this error before restarting.")  # every retry would meet it the same way
        # stderr_failure only reports this after confirming the selected primary stream was refused;
        # a title request can fail for the same reason while the main model turn still works. Pause
        # just this helper with a model choice, never the whole account's cooldown.
        if any(FREE_MODEL_ALLOWANCE.search(f) for f in stream_errors):
            raise Fatal(f"{agents.FREE_ALLOWANCE} for the selected model. Choose an OpenCode Go model "
                        "in Add agents, or wait for the free allowance to reset.")
        # Raw stderr (including title requests) still carries the provider's "usage limit" wording.
        # Strip it so a free-tier refusal cannot publish the account-wide cooldown.
        limit_text = FREE_MODEL_ALLOWANCE.sub("", everything)
        quota_error = k.quota_error(state, code, list(errors), limit_text if LIMIT.search(limit_text) else "")
        if quota_error:
            s.limited = True  # whatever the exit code: Claude Code says so in an ordinary result
            s.limit_until = limit_reset(quota_error)
            # Persist the cooldown before closing the session. Connectors with shared waits
            # need it visible before another helper starts a paid request.
            from . import session_followups
            session_followups.remember_limit(self, s, (s.limit_until or time.time()+LIMIT_WAIT_FIRST)+LIMIT_RESET_MARGIN)
            s.error = "Provider usage limit reached; waiting for reset."
            s.push('info', s.error)
            return False
        elif code != 0 and (why := no_credit(everything)):
            raise Fatal(why)  # every agent on this account fails the same way until it's topped up
        if (agent.id, s.slug) not in pending and re.search(r"invalid API token|(?:decomp tools|decomp MCP server)[^\n]{0,100}(?:not available|aren't available|not connected|unavailable)|none of the decomp tools|no decomp tools", everything, re.I):
            raise Fatal("The helper lost access to the app's tools. Restart this helper to reconnect; repeated paid retries are paused.")
        if "Toolchain infrastructure failure" in everything:
            raise Fatal("The compiler/converter setup failed. Fix the toolchain before restarting this helper; repair retries are paused.")
        capacity = PROVIDER_CAPACITY.search("\n".join([*errors, last_error]))
        if code != 0 and (THROTTLED.search(everything) or capacity):
            s.throttled = True
            if capacity:
                s.error = 'No capacity available for model at the provider.'
                s.push('info', 'Provider model capacity is unavailable; waiting before retrying.')
        if code != 0 and _SIGNED_OUT.search(everything):
            s.signed_out = True
            s.error = f"{k.name} isn't signed in on this computer. {k.signin_for(s.options)}"
            s.push("error", s.error)
            return False
        if (code != 0 or not saw_tool) and AUTH_FAILED.search(everything):
            s.auth_failed = True
            said_it = next((t for t in [*errors, *said] if AUTH_FAILED.search(t)), "")
            s.error = said_it.strip()[:200] or "its sign-in failed"
            s.push("error", f"{k.name}'s sign-in failed (exit code {code}): {s.error}")
            return False
        if s.throttled:
            return False  # provider concurrency backoff must not spend the handshake retry
        if not s.limited and k.exit_reason(state) == 'output_limit':
            from . import session_followups
            # Clear every incomplete conversation, including the one that pauses
            # retries, so a later manual Start also begins from saved app state.
            s.options.pop('resume_conversation', None)
            s.options.pop('focus_conversation', None)
            self._save(s)
            if s.output_limit_retries:
                raise Fatal('The model reached its output limit again after one recovery attempt. '
                            'Automatic retries paused; saved candidates are retained. '
                            'Review the transcript and use smaller edits or another model before pressing Start.')
            s.output_limit_retries += 1
            s.continuation_note = session_followups.OUTPUT_RECOVERY
            s.error = 'The model response reached its output limit; the unfinished tool call was not confirmed.'
            s.push('error', s.error)
            s.push('info', 'One fresh-session recovery will request smaller edits and re-read the live candidate. '
                   'A repeated output-limit failure pauses automatic retries.')
            return False
        if (agent.id, s.slug) in pending and not s.limited and not s.auth_failed:
            s.tool_handshake_failures += 1
            message = 'CLI tool handshake was not completed: the server preflight passed, but this agent never successfully called project_info. No new function was handed over.'
            if connection_diagnostics:message += ' '+' '.join(connection_diagnostics)
            if errors:message += ' CLI startup diagnostics: '+ ' · '.join(list(errors)[-3:])[-600:]
            if s.tool_handshake_failures <= 1:
                raise ToolConnectionUnavailable(message+' Reconnecting once; this requires another model request.')
            raise Fatal(message+' Automatic retries paused after two attempts. Review the CLI MCP startup diagnostics.')
        s.tool_handshake_failures = 0
        if s.tool_handshake_required and (agent.id, s.slug) not in pending:
            saw_tool = True  # the authenticated server observed the actual CLI, even if its stdout omitted tool events
        if code != 0:
            if code < 0:
                try:
                    signal_name = signal.Signals(-code).name
                except ValueError:
                    signal_name = str(-code)
                s.push('termination', f'Helper exited from signal {signal_name}; no app termination request recorded on this path. '
                       'An external kill or resource pressure is possible; the signal alone does not identify the cause.')
            tail =" · ".join(list(errors)[-3:]) or last_error or f"exited with code {code}"
            s.error = tail[:300]
            s.push("error", f"exited with code {code}: {tail[:600]}" if tail != f"exited with code {code}" else tail)
            return False
        if not saw_tool:
            s.error = "the agent never used the decomp tools" + (f": {list(errors)[-1]}" if errors else "")
            s.push("error", s.error)
            return False
        s.error = ""
        return True
