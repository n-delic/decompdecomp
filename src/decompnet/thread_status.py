"""What a long-running thread is doing right now, in words, for the Background work panel.

A thread row there showed only its fixed purpose ("Restores background work after startup.") and its CPU. A user saw
`resume-work` at 100% for over 30 minutes, after every restart, with nothing saying which project or step it was on.
Code that runs on such a thread names its step here (`step("Restarting helpers", project=slug)`) and, when it has
counts, its progress; the panel shows them beside the thread. Nothing here is required: a thread that never
reports shows its purpose alone, as before.
"""
from __future__ import annotations

import threading
from contextlib import contextmanager

_lock = threading.Lock()
_status: dict[int, dict] = {}  # native thread id -> {"text", "project", "done", "total"}


def set(text: str, *, project: str | None = None) -> None:  # noqa: A001 (thread_status.set reads as intended)
    """This thread's current step; its counts start over."""
    native = threading.get_native_id()
    with _lock:
        _status[native] = {"text": str(text)[:200], "project": project, "done": None, "total": None}


def progress(done: int | None, total: int | None, text: str | None = None) -> None:
    """Counts for this thread's current step (and, optionally, a new description of it)."""
    native = threading.get_native_id()
    with _lock:
        row = _status.setdefault(native, {"text": "", "project": None, "done": None, "total": None})
        row["done"], row["total"] = done, total
        if text is not None:
            row["text"] = str(text)[:200]


def clear() -> None:
    with _lock:
        _status.pop(threading.get_native_id(), None)


def get(native_id: int | None) -> dict | None:
    with _lock:
        row = _status.get(native_id) if native_id is not None else None
        return dict(row) if row else None


def prune(alive: set[int]) -> None:
    """Forget threads that ended (their ids can be reused)."""
    with _lock:
        for native in [n for n in _status if n not in alive]:
            del _status[native]


@contextmanager
def step(text: str, *, project: str | None = None):
    """`with thread_status.step("Opening project", project=slug):` the step this thread is on, put back afterwards."""
    native = threading.get_native_id()
    with _lock:
        before = _status.get(native)
        before = dict(before) if before else None
    set(text, project=project)
    try:
        yield
    finally:
        with _lock:
            if before is None:
                _status.pop(native, None)
            else:
                _status[native] = before
