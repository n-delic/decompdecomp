"""One memory ceiling for the whole Deep Permuter: half the computer's RAM, all its processes together.

Three repair families built every candidate before keeping 40, and one search process reached 22 GB, with the
computer swapping and nothing to stop it: the per-compiler limits don't cover the search processes, and the Rust
lane's own recycle (rust_permuter.lanes_max_rss_bytes) only stops giving an over-cap process new work. Every search
process is registered here as it starts (`watch`). While the processes under them use more than the ceiling
together, the biggest one is killed; the search records that function as an error and its own recovery starts a
fresh process. DECOMP_DEEP_MAX_RAM_PERCENT changes the share, `0` or `off` turns it off.

Memory is what the system charges the process: on macOS its footprint, which counts compressed and swapped pages
(resident size alone shrinks just when a runaway process starts to swap), on Linux resident plus swap. Windows has
no reader here yet, so no ceiling (ROADMAP.md).
"""

from __future__ import annotations

import logging
import os
import signal
import struct
import sys
import threading
import time
from pathlib import Path

from .. import limits

log = logging.getLogger("decompdecomp")
DEFAULT_PERCENT = 50
CHECK_SECONDS = 0.5

_LOCK = threading.Lock()
_ROOTS: list = []  # the Popen-like handles (`pid`, `poll()`) of the search processes running
_THREAD: threading.Thread | None = None


def ceiling_bytes() -> int:
    """The most memory the Deep Permuter's processes may use together, or 0 for no ceiling."""
    raw = os.environ.get("DECOMP_DEEP_MAX_RAM_PERCENT", "").strip().lower()
    if raw == "off":
        return 0
    try:
        percent = float(raw) if raw else DEFAULT_PERCENT
    except ValueError:
        percent = DEFAULT_PERCENT
    if not 0 < percent <= 100:
        return 0 if percent == 0 else limits._total_memory() * DEFAULT_PERCENT // 100
    return int(limits._total_memory() * percent / 100)


def watch(process):
    """Count `process` and everything it starts against the ceiling until it ends. Returns it."""
    global _THREAD
    with _LOCK:
        _ROOTS[:] = [root for root in _ROOTS if root.poll() is None]
        _ROOTS.append(process)
        if os.name != "nt" and (_THREAD is None or not _THREAD.is_alive()):
            _THREAD = threading.Thread(target=_run, daemon=True, name="deep-memory-ceiling")
            _THREAD.start()
    return process


def _memory_of(pid: int, resident: int) -> int:
    if sys.platform == "darwin":
        lib = limits._libproc()
        if lib is not None:
            import ctypes
            usage = ctypes.create_string_buffer(96)  # <sys/resource.h>: rusage_info_v0, ri_phys_footprint at 72
            if lib.proc_pid_rusage(pid, 0, usage) == 0:
                return struct.unpack_from("=Q", usage, 72)[0]
    elif sys.platform.startswith("linux"):
        try:
            for line in Path(f"/proc/{pid}/status").read_text(encoding="ascii", errors="replace").splitlines():
                if line.startswith("VmSwap:"):
                    return resident + int(line.split()[1]) * 1024
        except (OSError, ValueError, IndexError):
            pass
    return resident


def check() -> int | None:
    """One look: kill the biggest search process when they are over the ceiling together. Returns its pid."""
    ceiling = ceiling_bytes()
    with _LOCK:
        roots = [root.pid for root in _ROOTS if root.poll() is None]
    if not ceiling or not roots:
        return None
    children, resident = limits._process_memory_snapshot()
    seen: set[int] = set()
    pending = list(roots)
    while pending:
        pid = pending.pop()
        if pid not in seen:
            seen.add(pid)
            pending.extend(children.get(pid, ()))
    seen.discard(os.getpid())
    used = {pid: _memory_of(pid, resident[pid]) for pid in seen if pid in resident}
    total = sum(used.values())
    if total <= ceiling:
        return None
    biggest = max(used, key=used.get)
    try:
        os.kill(biggest, signal.SIGKILL)
    except OSError:
        return None
    log.warning("The Deep Permuter used %d MB, over its ceiling of %d MB (half this computer's memory by default): "
                "stopped its biggest process (pid %d, %d MB).", total >> 20, ceiling >> 20, biggest, used[biggest] >> 20)
    return biggest


def _run() -> None:
    while True:
        time.sleep(CHECK_SECONDS)
        try:
            # a killed process stays in a snapshot for a moment: look again only once that one is stale
            if check() is not None:
                time.sleep(2)
        except Exception:  # noqa: BLE001 - one bad look must not end the ceiling
            log.exception("Deep Permuter memory check failed")
