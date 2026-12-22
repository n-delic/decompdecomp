"""The threads of the background compiler surveys (ROM: engine/compilers.py, project files: filecompilers.py),
so that whatever replaces a game's functions can stop one first.

A reimport used to refuse while a survey ran. Opening Settings starts one by itself (compiler_answer), with no Stop,
so the button that reimports the game, on that same page, answered "wait for the compiler survey to finish". A survey
is only the app's own checking: it stops, and the next look at the compiler panel starts it again.
"""

from __future__ import annotations

import threading
from collections import Counter
from contextlib import contextmanager


class SurveyStopped(Exception):
    """The survey was told to stop (not a NetworkError: a survey skips a file that raises one and goes on)."""


class SurveyRuns:
    def __init__(self):
        self._lock = threading.Lock()
        self._running: dict[str, tuple[threading.Event, threading.Thread]] = {}
        self._paused: Counter[str] = Counter()

    def paused(self, slug: str) -> bool:
        with self._lock:
            return bool(self._paused[slug])

    def start(self, slug: str, run, name: str, background: bool = True) -> None:
        """`run(check)` in a thread of its own; `check()` raises SurveyStopped once the survey must stop."""
        stop = threading.Event()

        def check():
            if stop.is_set():
                raise SurveyStopped

        thread = threading.Thread(target=run, args=(check,), daemon=True, name=name)
        with self._lock:
            if self._paused[slug]:
                return
            if background:
                self._running[slug] = stop, thread
                thread.start()
                return
        run(check)

    @contextmanager
    def pause(self, slug: str, check_cancel=lambda: None):
        """Stop the project's survey, wait for it to end, and start no other until the block is left."""
        with self._lock:
            self._paused[slug] += 1
            running = self._running.get(slug)
        try:
            if running:
                stop, thread = running
                stop.set()
                while thread.is_alive():
                    check_cancel()
                    thread.join(0.1)
            yield
        finally:
            with self._lock:
                self._paused[slug] -= 1
