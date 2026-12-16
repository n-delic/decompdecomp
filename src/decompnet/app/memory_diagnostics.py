"""Lightweight, zero-tracemalloc in-process memory diagnostics for pinpointing RSS growth.

Reads process RSS, Python GC generation counts, and entry counts / byte estimates of the top
in-process caches in <5 ms without walking Python object graphs.
"""
from __future__ import annotations

import ctypes
import gc
import os
import sys
import time
from pathlib import Path


def process_rss_bytes() -> int:
    """Current resident set size in bytes (live RSS on Linux/macOS, falling back to peak RSS)."""
    # Linux: /proc/self/statm field 2 is resident pages
    if sys.platform.startswith('linux'):
        try:
            parts = Path('/proc/self/statm').read_text(encoding='ascii').split()
            if len(parts) >= 2:
                return int(parts[1]) * os.sysconf('SC_PAGE_SIZE')
        except OSError:
            pass
    # macOS: Mach task_info(MACH_TASK_BASIC_INFO) gives live resident_size
    if sys.platform == 'darwin':
        try:
            libc = ctypes.CDLL(None)
            mach_task_self = libc.mach_task_self
            mach_task_self.restype = ctypes.c_uint

            class _TimeValue(ctypes.Structure):
                _fields_ = [('seconds', ctypes.c_int32), ('microseconds', ctypes.c_int32)]

            class _MachTaskBasicInfo(ctypes.Structure):
                _fields_ = [
                    ('virtual_size', ctypes.c_uint64),
                    ('resident_size', ctypes.c_uint64),
                    ('resident_size_max', ctypes.c_uint64),
                    ('user_time', _TimeValue),
                    ('system_time', _TimeValue),
                    ('policy', ctypes.c_int32),
                    ('suspend_count', ctypes.c_int32),
                ]

            MACH_TASK_BASIC_INFO = 20
            info = _MachTaskBasicInfo()
            count = ctypes.c_uint32(ctypes.sizeof(info) // ctypes.sizeof(ctypes.c_int32))
            kr = libc.task_info(
                mach_task_self(),
                MACH_TASK_BASIC_INFO,
                ctypes.byref(info),
                ctypes.byref(count),
            )
            if kr == 0 and info.resident_size > 0:
                return int(info.resident_size)
        except Exception:
            pass
    try:
        import resource
        ru = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return int(ru) if sys.platform == 'darwin' else int(ru) * 1024
    except Exception:
        return 0


def peak_rss_bytes() -> int:
    """Process peak resident set size in bytes."""
    try:
        import resource
        ru = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return int(ru) if sys.platform == 'darwin' else int(ru) * 1024
    except Exception:
        return 0


def _len_of(obj) -> int:
    try:
        return len(obj) if obj is not None else 0
    except TypeError:
        return 0


def _read_cache_stats(store) -> tuple[int, int]:
    rc = getattr(store, 'read_cache', None)
    if rc is None:
        return 0, 0
    if hasattr(rc, 'stats'):
        s = rc.stats()
        return int(s.get('entries', 0)), int(s.get('bytes', 0))
    return _len_of(getattr(rc, 'entries', None)), 0


def _idle_readers(store) -> int:
    return _len_of(getattr(store, '_readers', None))


def memory_diagnostics(net, *, jobs=None, manager=None) -> dict:
    """Return a JSON-serializable snapshot of process RSS, GC state, and top cache sizes (<5 ms)."""
    started = time.perf_counter()
    rss = process_rss_bytes()
    peak = peak_rss_bytes()

    # Core ROM / symbol / xref / ops caches
    roms = getattr(net, '_roms', None) or {}
    rom_bytes = 0
    for item in list(roms.values()):
        if isinstance(item, tuple) and item and isinstance(item[0], (bytes, bytearray)):
            rom_bytes += len(item[0])

    # Open project stores & ReadCache totals
    catalog_store = getattr(net, 'store', None)
    cat_rc_entries, cat_rc_bytes = _read_cache_stats(catalog_store)
    cat_readers = _idle_readers(catalog_store)

    files = getattr(net, '_project_files', None)
    opened_stores = list(getattr(files, 'opened', {}).values()) if files is not None else []
    proj_rc_entries = 0
    proj_rc_bytes = 0
    proj_readers = 0
    for st in opened_stores:
        e, b = _read_cache_stats(st)
        proj_rc_entries += e
        proj_rc_bytes += b
        proj_readers += _idle_readers(st)

    # Progress caches
    prog = getattr(net, 'progress', None)
    file_cache = getattr(prog, 'file_cache', None)
    from .. import payload_storage
    from . import context_trim, reuse_donors, similar_matches
    from . import progress as progress_mod
    from . import twins as twins_mod

    # View snapshots
    snapshots = net.__dict__.get('_view_snapshots')

    # Fork engine
    forks = getattr(net, 'forks', None)

    # Sweeps
    sweeps = getattr(net, 'deep_sweeps', None)

    # Twins instance
    twins_inst = getattr(net, 'twins', None)

    caches = {
        'core': {
            'roms': len(roms),
            'rom_bytes': rom_bytes,
            'syms': _len_of(getattr(net, '_syms', None)),
            'xrefs': _len_of(getattr(net, '_xrefs', None)),
            'ops': _len_of(getattr(net, '_ops', None)),
            'asm_names': _len_of(getattr(net, '_asm_names', None)),
            'cmaps': _len_of(getattr(net, '_cmaps', None)),
            'headers': _len_of(getattr(net, '_headers', None)),
            'diffs': _len_of(getattr(net, '_diffs', None)),
            'images': _len_of(net.__dict__.get('_images')),
            'slot_images': _len_of(net.__dict__.get('_slot_images')),
        },
        'stores': {
            'opened_projects': len(opened_stores),
            'project_openers': dict(sorted(getattr(files, 'openers', {}).items(), key=lambda kv: -kv[1])[:20]),
            'closed_projects': getattr(files, 'closed', 0),
            'cold_projects_kept': getattr(files, 'kept', {}),
            'borrowed_projects': getattr(files, 'borrows', {}),
            'catalog_idle_readers': cat_readers,
            'project_idle_readers': proj_readers,
            'catalog_read_cache_entries': cat_rc_entries,
            'catalog_read_cache_bytes': cat_rc_bytes,
            'project_read_cache_entries': proj_rc_entries,
            'project_read_cache_bytes': proj_rc_bytes,
        },
        'progress': {
            'file_cache_entries': _len_of(getattr(file_cache, 'files', None)),
            'file_cache_bytes': int(getattr(file_cache, 'bytes', 0) or 0),
            'baselines': _len_of(getattr(prog, 'baselines', None)),
            'signatures': _len_of(getattr(prog, 'signatures', None)),
            'stat_hash_cache': _len_of(getattr(progress_mod, '_stat_hash_cache', None)),
        },
        'view_snapshots': {
            'ready': _len_of(getattr(snapshots, 'ready', None)),
            'maps': _len_of(getattr(snapshots, 'maps', None)),
        },
        'network': {
            'last_diffs': _len_of(getattr(net, '_last_diffs', None)),
            'compiled': _len_of(getattr(net, '_compiled', None)),
            'function_owners': _len_of(getattr(net, '_function_owners', None)),
            'parent_rows': _len_of(net.__dict__.get('_parent_rows')),
            'agent_outcomes': _len_of(net.__dict__.get('_agent_outcomes')),
            'search_evidence': _len_of(net.__dict__.get('_search_evidence')),
            'repair_compile_outputs': _len_of(net.__dict__.get('_repair_compile_outputs')),
            'candidate_diagnostics': _len_of(net.__dict__.get('_candidate_diagnostics')),
            'attempt_locks': _len_of(getattr(net, '_attempt_locks', None)),
        },
        'forkengine': {
            'indexes': _len_of(getattr(forks, '_index', None)),
            'scores': _len_of(getattr(forks, '_scores', None)),
            'best_diffs': _len_of(getattr(forks, '_best_diffs', None)),
            'direct_cmds': _len_of(getattr(forks, '_direct_cmds', None)),
        },
        'payload_storage': {
            'cache_entries': _len_of(getattr(payload_storage, '_cache', None)),
            'cache_bytes': int(getattr(payload_storage, '_cache_bytes', 0) or 0),
            'verified_entries': _len_of(getattr(payload_storage, '_verified', None)),
        },
        'twins': {
            'prints_cache': _len_of(getattr(twins_mod, '_PRINTS_CACHE', None)),
            'instance_prints': _len_of(getattr(twins_inst, '_prints', None)),
        },
        'global_caches': {
            'reuse_donors_shapes': _len_of(getattr(reuse_donors, '_SHAPES', None)),
            'reuse_donors_raw_targets': _len_of(getattr(reuse_donors, '_RAW_TARGETS', None)),
            'similar_matches_priorities': _len_of(getattr(similar_matches, '_PRIORITIES', None)),
            'context_trim_entries': _len_of(getattr(context_trim, '_VERIFY_CACHE', None)),
            'context_trim_bytes': int(getattr(context_trim, '_VERIFY_CACHE_BYTES', 0) or 0),
        },
        'deep_sweeps': {
            'active': _len_of(getattr(sweeps, 'active', None)),
            'ready_stores': _len_of(getattr(sweeps, 'ready', None)),
        },
    }

    if jobs is not None:
        all_jobs = list(getattr(jobs, 'jobs', {}).values())
        running = sum(1 for j in all_jobs if j.get('state') == 'running')
        caches['jobs'] = {'total': len(all_jobs), 'running': running, 'finished': len(all_jobs) - running}

    if manager is not None:
        sessions = list(getattr(manager, 'sessions', {}).values())
        from .agents import LIVE
        live = sum(1 for s in sessions if getattr(s, 'state', None) in LIVE)
        caches['agents'] = {'sessions': len(sessions), 'live': live}

    return {
        'rss_bytes': rss,
        'rss_mb': round(rss / (1024 * 1024), 2),
        'peak_rss_bytes': peak,
        'peak_rss_mb': round(peak / (1024 * 1024), 2),
        'gc': {
            'counts': list(gc.get_count()),
            'thresholds': list(gc.get_threshold()),
            'frozen': gc.get_freeze_count(),
        },
        'caches': caches,
        'elapsed_ms': round((time.perf_counter() - started) * 1000, 3),
    }
