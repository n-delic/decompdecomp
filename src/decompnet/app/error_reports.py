"""Crash reports the user agreed to send: off until they say yes (the question is asked once, and Settings has the
switch), so a problem can be seen without them having to send their log.

Python's logged errors are caught here; the page's script errors come through /api/log (page) and the panics and
crashes of the Rust programs from whoever runs them (rust_stopped).

A report is made of what the app's own code says: the kind of error, where it happened (file, line and function),
the logging call's text before its values were filled in, and the exception's first line with paths, addresses,
quoted text and long tokens taken out. Never source lines, the log itself, project files or game data. The receiver
is a Cloudflare Worker of the project's own (URL; DECOMP_ERROR_REPORTS_URL for tests). Without one there is nothing
to ask and nothing is sent."""

from __future__ import annotations

import errno
import hashlib
import json
import logging
import os
import platform
import queue
import re
import sys
import threading
import traceback
import urllib.request
from pathlib import Path

from .. import __version__
from ..https import ssl_context

URL = "https://errors.decompile.wtf/report"  # the deployed Worker (its own repository, private)
PER_RUN = 20  # different errors sent in one run, at most: a fault in a loop stays one report
# Errors that say what the user should do, not that the app is broken (by class name, subclasses included).
EXPECTED = {"NetworkError", "RomError", "ToolchainError", "KeyboardInterrupt", "SystemExit", "CancelledError"}

_PRIVATE = (
    (re.compile(r"\b[a-z][a-z0-9+.-]*://\S+", re.I), "<url>"),
    (re.compile(r"\"[^\"\n]*\"|(?<![A-Za-z])'[^'\n]*'|`[^`\n]*`"), "<text>"),
    # A quote left open (a message cut mid-quote, as a Rust panic's can be): all that follows it.
    (re.compile(r"(?:[\"`]|(?<![A-Za-z])').*$"), "<text>"),
    # From a path's start to the line's end or a colon: folder names have spaces.
    (re.compile(r"(?<![\w<])(?:[A-Za-z]:\\|\\\\|~[/\\]|/)[^:\n]*"), "<path>"),
    (re.compile(r"\S+@\S+\.\w+"), "<email>"),
    (re.compile(r"\b(?=[\w-]*\d)[\w-]{20,}\b"), "<token>"),
)


def scrub(text: str, limit: int = 300) -> str:
    """The first line of `text` with what could name the user, their files or their game taken out."""
    line = (str(text).strip().splitlines() or [""])[0][:2000]
    for pattern, replacement in _PRIVATE:
        line = pattern.sub(replacement, line)
    return line[:limit]


def _where(filename: str) -> str:
    """A source file by its place in the app or a library, never by its place on this computer."""
    path = filename.replace("\\", "/")
    for marker in ("/decompnet/", "/site-packages/"):
        if marker in path:
            return marker.strip("/").replace("site-packages", "lib") + "/" + path.split(marker, 1)[1]
    return path.rsplit("/", 1)[-1]


def report(record: logging.LogRecord, commit: str = "") -> dict | None:
    """What would be sent for one logged error, or None when it isn't the app's fault or says nothing of it."""
    exc = record.exc_info if isinstance(record.exc_info, tuple) else sys.exc_info()
    kind, value, tb = exc if exc and exc[0] else (None, None, None)
    if kind is None and not record.name.startswith(("decompdecomp", "decompnet")):
        return None
    if kind is not None and EXPECTED & {c.__name__ for c in kind.__mro__}:
        return None
    # A full disk or quota (a crash report: publishing settings could not be written) is the computer's state, not a
    # fault in the app; the job shows the user what to free (storage_errors). Too many open files still reports: a leak.
    if getattr(value, "errno", None) in {errno.ENOSPC, getattr(errno, "EDQUOT", errno.ENOSPC)}:
        return None
    if _ending(record, value):
        return None
    frames = _frames(tb)
    # With values to fill in, `msg` is the code's own words; without, it may be a finished sentence.
    template = str(record.msg)[:300] if record.args else scrub(record.msg)
    name = kind.__name__ if kind else ""
    # A failed command's words are a compiler's or a tool's: they can quote the game's code.
    said = "" if kind is None else _said(value)
    # A wrapper ("unexpected tool error") says nothing alone: add what it was raised from.
    seen = {id(value)}
    while value is not None:
        value = value.__cause__ or (None if value.__suppress_context__ else value.__context__)
        if value is None or id(value) in seen:
            break
        seen.add(id(value))
        # A worker process's error (deep_lanes.LaneFailure) carries its own type's name and frames.
        frames += [f"caused by {getattr(value, 'remote_type', None) or type(value).__name__}: {_said(value)}",
                   *_frames(value.__traceback__), *getattr(value, "remote_frames", ())]
    return _report(record.name, record.levelname, name, said, template, frames, commit)


def _ending(record: logging.LogRecord, value) -> bool:
    """The app quitting, not a fault: background work refused by an interpreter that is exiting, and uvicorn cancelling the
    requests still open after the graceful-shutdown deadline the app sets on purpose (cli.server_config: 5 s). Reports showed
    both at every quit; a save that the exit stopped is reported where it fails (progress.flush saves in place)."""
    if isinstance(value, RuntimeError) and str(value) == "cannot schedule new futures after interpreter shutdown":
        return True
    # The terminal of the text interface was closed under it (a report: EIO in Textual's thread that writes to it).
    if (getattr(value, "errno", None) == errno.EIO and record.name == "decompdecomp"
            and any("/textual/drivers/" in frame for frame in _frames(value.__traceback__))):
        return True
    # Ctrl-C reaches a deep lane's child too, and its parent raises the child's KeyboardInterrupt as a RuntimeError
    # (deep_lanes.LaneFailure keeps the child's type): a report showed it as "Deep search failed".
    seen = set()
    while value is not None and id(value) not in seen:
        seen.add(id(value))
        if (isinstance(value, (KeyboardInterrupt, SystemExit))
                or getattr(value, "remote_type", None) in {"KeyboardInterrupt", "SystemExit"}):
            return True
        value = value.__cause__ or (None if value.__suppress_context__ else value.__context__)
    return record.name == "uvicorn.error" and str(record.msg).startswith("Cancel %s running task(s), timeout graceful shutdown")


def _frames(tb) -> list[str]:
    return [f"{_where(f.filename)}:{f.lineno} in {f.name}"
            for f in traceback.extract_tb(tb, limit=-30)] if tb else []


# Python's "cannot import name 'x' from 'package.module' (path)": the two names are the app's or a library's.
_IMPORT_NAME = re.compile(r"cannot import name '([\w.]+)' from (partially initialized module )?'([\w.]+)'(.*?)(?: \(([^()]*)\))?$")


def _said(value: BaseException) -> str:
    # A failed command's words are a compiler's or a tool's: they can quote the game's code.
    if type(value).__name__ in ("CalledProcessError", "TimeoutExpired"):
        return ""
    # An import that names code, not the user's data: keep the names and where the module was read from (a library's
    # source, its compiled build or another install), which the quotes would otherwise hide.
    found = _IMPORT_NAME.match(str(value).strip()) if isinstance(value, ImportError) else None
    if found:
        name, partial, module, rest, path = found.groups()
        return scrub(f"cannot import name {name} from {partial or ''}{module}{rest or ''}"
                     + (f" ({_where(path)})" if path else ""))
    return scrub(value)


def _report(logger: str, level: str, kind: str, message: str, template: str, frames: list[str], commit: str) -> dict:
    print_ = hashlib.sha256("\n".join([kind, logger, template, *frames]).encode()).hexdigest()[:32]
    return {"fingerprint": print_, "version": __version__, "commit": commit[:12],
            "system": f"{platform.system()} {platform.release()} {platform.machine()}",
            "python": platform.python_version(), "logger": logger, "level": level,
            "type": kind, "message": message, "template": template, "trace": "\n".join(frames)[-4000:]}


# `at name (http://host/assets/js/x.js:1:2)` (Chromium) and `name@http://host/assets/js/x.js:1:2` (WebKit).
_JS_FRAME = re.compile(r"^\s*(?:at (?:async )?)?(?:([\w$.<>\[\] ]{1,80}?)(?:@| \())?\S*?([\w.-]+\.js):(\d+):(\d+)\)?\s*$")


def page_report(message: str, where: str, stack: str, commit: str = "") -> dict:
    """An error in the page's own scripts: its frames keep the script's name, never the address it was served from."""
    frames = []
    for line in [*str(stack).splitlines()[:30], str(where)]:
        if found := _JS_FRAME.match(line):
            function, script, row, column = found.groups()
            frames.append(f"{script}:{row}:{column}" + (f" in {function.strip()}" if function else ""))
            if line == where and len(frames) > 1:
                frames.pop()  # the stack already said where
    named = re.match(r"(?:Uncaught )?([A-Za-z]*Error): (.*)", str(message), re.S)
    kind, said = named.groups() if named else ("JavaScriptError", str(message))
    return _report("page", "ERROR", kind, scrub(said), "", frames, commit)


_PANIC = re.compile(r"panicked at (.+?):(\d+):(\d+)")
# Exit codes that mean the program crashed (a signal such as SIGSEGV or SIGABRT), not that it was asked to end.
_CRASHES = {-4, -6, -7, -8, -10, -11}


def rust_report(program: str, lines: list[str], code: int | None, commit: str = "") -> dict | None:
    """A Rust program's panic, from what it wrote to standard error, or its crash by its exit code. None for an
    ordinary end."""
    found = None
    for i, line in enumerate(lines):
        if at := _PANIC.search(line):
            found = at, lines[i + 1] if i + 1 < len(lines) else ""
    if found:
        at, said = found
        # The last three parts place a file in this program or a crate, without the builder's folders.
        place = "/".join(at[1].replace("\\", "/").split("/")[-3:])
        return _report(program, "CRITICAL", "RustPanic", scrub(said), "", [f"{place}:{at[2]}:{at[3]}"], commit)
    if code is not None and (code in _CRASHES or code >= 0x80000000):  # (Windows: an NTSTATUS)
        return _report(program, "CRITICAL", "RustCrash", f"exit {code}", "", [], commit)
    return None


def rust_stopped(program: str, lines, code: int | None = None) -> None:
    """Tell the reporter a Rust program ended or wrote to standard error. A process without one (a worker lane's)
    gets its own, on the same home and so the same answer."""
    try:
        reporter = next((h for h in logging.getLogger().handlers if isinstance(h, Reporter)), None)
        if reporter is None:
            from .edition import home_dir
            reporter = install(home_dir() / ".decomp")
        reporter.submit(rust_report(program, list(lines), code, reporter.commit))
    except Exception:  # noqa: BLE001  reporting an error must never make another
        pass


def _post(url: str, data: dict) -> None:
    request = urllib.request.Request(url, data=json.dumps(data).encode(), method="POST",
                                     headers={"Content-Type": "application/json", "User-Agent": "decompdecomp"})
    with urllib.request.urlopen(request, timeout=10, context=ssl_context()):
        pass


class Reporter(logging.Handler):
    """Watches the root logger for errors and sends them from its own thread, so nothing waits for the network."""

    def __init__(self, home: Path, commit: str = "", *, url: str | None = None, send=_post):
        super().__init__(logging.ERROR)
        self.path = Path(home) / "error-reports.json"
        self.url = os.environ.get("DECOMP_ERROR_REPORTS_URL", URL) if url is None else url
        self.commit, self.send = commit, send
        self.enabled = self._read()
        self.sent: set[str] = set()
        self.submitting = threading.Lock()
        self.waiting: queue.Queue = queue.Queue(PER_RUN)
        self.thread: threading.Thread | None = None

    def _read(self) -> bool | None:
        """The user's answer; None while they haven't been asked."""
        try:
            value = json.loads(self.path.read_text(encoding="utf-8")).get("enabled")
        except (OSError, ValueError, AttributeError):
            return None
        return value if isinstance(value, bool) else None

    def choose(self, enabled: bool) -> None:
        if not isinstance(enabled, bool):
            raise ValueError("Say whether to send error reports: yes or no.")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps({"enabled": enabled}), encoding="utf-8")
        self.enabled = enabled

    def status(self) -> dict:
        return {"available": bool(self.url), "enabled": self.enabled}

    def emit(self, record: logging.LogRecord) -> None:
        if not (self.enabled and self.url):
            return
        try:
            self.submit(report(record, self.commit))
        except Exception:  # noqa: BLE001  reporting an error must never make another
            pass

    def page(self, message: str, where: str, stack: str) -> None:
        """An error from the page's scripts."""
        try:
            self.submit(page_report(message, where, stack, self.commit))
        except Exception:  # noqa: BLE001
            pass

    def submit(self, data: dict | None) -> None:
        """Queue one report, unless the user didn't agree, it was sent already or this run sent its share."""
        if not (self.enabled and self.url) or data is None:
            return
        with self.submitting:
            if len(self.sent) >= PER_RUN or data["fingerprint"] in self.sent:
                return
            self.sent.add(data["fingerprint"])
            self.waiting.put_nowait(data)
            if self.thread is None:
                self.thread = threading.Thread(target=self._run, daemon=True, name="error-reports")
                self.thread.start()

    def _run(self) -> None:
        while True:
            data = self.waiting.get()
            try:
                if self.enabled:  # switched off since it was queued
                    self.send(self.url, data)
            except Exception:  # noqa: BLE001  offline or refused: the log still has it, and nothing is retried
                pass
            finally:
                self.waiting.task_done()


def install(home: Path, commit: str = "") -> Reporter:
    """The one reporter on the root logger (a second server in one process, as in tests, replaces it)."""
    root = logging.getLogger()
    for old in [h for h in root.handlers if isinstance(h, Reporter)]:
        root.removeHandler(old)
    reporter = Reporter(home, commit)
    root.addHandler(reporter)
    return reporter
