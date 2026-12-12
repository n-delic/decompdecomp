"""Crash reports the user agreed to send: off until they say yes (the question is asked once, and Settings has the
switch), so a problem can be seen without them having to send their log.

A report is made of what the app's own code says: the kind of error, where it happened (file, line and function),
the logging call's text before its values were filled in, and the exception's first line with paths, addresses,
quoted text and long tokens taken out. Never source lines, the log itself, project files or game data. The receiver
is a Cloudflare Worker of the project's own (URL; DECOMP_ERROR_REPORTS_URL for tests). Without one there is nothing
to ask and nothing is sent."""

from __future__ import annotations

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

URL = ""  # the deployed Worker's /report address
PER_RUN = 20  # different errors sent in one run, at most: a fault in a loop stays one report
# Errors that say what the user should do, not that the app is broken (by class name, subclasses included).
EXPECTED = {"NetworkError", "RomError", "ToolchainError", "KeyboardInterrupt", "SystemExit", "CancelledError"}

_PRIVATE = (
    (re.compile(r"\b[a-z][a-z0-9+.-]*://\S+", re.I), "<url>"),
    (re.compile(r"\"[^\"\n]*\"|(?<![A-Za-z])'[^'\n]*'|`[^`\n]*`"), "<text>"),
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
    frames = [f"{_where(f.filename)}:{f.lineno} in {f.name}"
              for f in traceback.extract_tb(tb, limit=-30)] if tb else []
    # With values to fill in, `msg` is the code's own words; without, it may be a finished sentence.
    template = str(record.msg)[:300] if record.args else scrub(record.msg)
    name = kind.__name__ if kind else ""
    # A failed command's words are a compiler's or a tool's: they can quote the game's code.
    said = "" if kind is None or name in ("CalledProcessError", "TimeoutExpired") else scrub(value)
    print_ = hashlib.sha256("\n".join([name, record.name, template, *frames]).encode()).hexdigest()[:32]
    return {"fingerprint": print_, "version": __version__, "commit": commit[:12],
            "system": f"{platform.system()} {platform.release()} {platform.machine()}",
            "python": platform.python_version(), "logger": record.name, "level": record.levelname,
            "type": name, "message": said, "template": template, "trace": "\n".join(frames)[-4000:]}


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
        if not (self.enabled and self.url) or len(self.sent) >= PER_RUN:
            return
        try:
            data = report(record, self.commit)
            if data is None or data["fingerprint"] in self.sent:
                return
            self.sent.add(data["fingerprint"])
            self.waiting.put_nowait(data)
            if self.thread is None:
                self.thread = threading.Thread(target=self._run, daemon=True, name="error-reports")
                self.thread.start()
        except Exception:  # noqa: BLE001  reporting an error must never make another
            pass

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
