"""Give freed memory back to the system.

After a burst (a donor search, a big save) the allocator keeps the pages it freed: a running app showed 5-7 GB of
freed-but-kept memory after a spike, so it looked like it still used 12 GB while 4 GB was live. macOS's
`malloc_zone_pressure_relief` and glibc's `malloc_trim` return them; elsewhere this does nothing."""
import ctypes
import ctypes.util
import sys
import threading
import time

MIN_INTERVAL_SECONDS = 60.0
_lock = threading.Lock()
_last = float('-inf')
_release = None


def _function():
    global _release
    if _release is None:
        _release = False
        try:
            if sys.platform == 'darwin':
                libc = ctypes.CDLL(ctypes.util.find_library('c'))
                relief = libc.malloc_zone_pressure_relief
                relief.argtypes, relief.restype = [ctypes.c_void_p, ctypes.c_size_t], ctypes.c_size_t
                _release = lambda: relief(None, 0)
            elif sys.platform.startswith('linux'):
                libc = ctypes.CDLL(ctypes.util.find_library('c') or 'libc.so.6')
                trim = libc.malloc_trim
                trim.argtypes, trim.restype = [ctypes.c_size_t], ctypes.c_int
                _release = lambda: trim(0)
        except (OSError, AttributeError):
            _release = False
    return _release


def release(force: bool = False) -> int:
    """Return freed pages to the system, at most once a minute unless forced; how many bytes, where known."""
    global _last
    function = _function()
    if not function:
        return 0
    with _lock:
        now = time.monotonic()
        if not force and now - _last < MIN_INTERVAL_SECONDS:
            return 0
        _last = now
    try:
        return int(function() or 0)
    except Exception:  # best effort: never let housekeeping fail its caller
        return 0
