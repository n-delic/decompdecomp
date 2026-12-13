"""A deep search's progress read the compile limit while its lanes opened and closed capacities, and the read ended
the search with "dictionary changed size during iteration" (compile_admission.Admission.limit)."""
import threading

from decompnet.compile_admission import Admission


class _Racing(dict):
    """Requests whose iteration lets another thread open a capacity halfway through it."""

    def __init__(self, admission, *args):
        super().__init__(*args)
        self.admission, self.opened, self.release = admission, threading.Event(), threading.Event()

    def values(self):
        for value in super().values():
            yield value
            if not self.opened.is_set() and not self.release.is_set():
                threading.Thread(target=self._open, daemon=True).start()
                self.opened.wait(0.3)  # without the lock the other thread changes the dict here

    def _open(self):
        with self.admission.capacity(5):
            self.opened.set()
            self.release.wait(5)


def test_limit_reads_requests_while_capacities_change():
    admission = Admission(2)
    with admission.capacity(3, foreground_reserve=1):
        racing = _Racing(admission, admission.requests)
        admission.requests = racing
        try:
            assert admission.limit == 4
            assert admission._background_limit() == 3
        finally:
            racing.release.set()
