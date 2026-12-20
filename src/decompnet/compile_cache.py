"""A persistent, content-addressed store of objects the single-function compiler built successfully.

The per-worker session cache (compile_sessions.py) forgets everything when a search ends, so a restarted app, the
next search, a render worker or the permuter's worker compiled the same C with the same compiler again. This store
keeps those objects on disk under the data home, shared by every process that uses it.

It is reached only from `compiler.compile_source`, at the same places and under the same eligibility rules as the
session cache, and is keyed by that cache's exact key plus what a key that outlives the process also needs: the
compiler's pinned manifest and the content of every program on its command line (the session key has only their
size and modification time), the code that writes the compiler's input, the sandbox mode and this store's format.
Anything this process cannot fingerprint (a folder no manifest pins, a program found on PATH, WSL and the Linux
VM's copies) compiles as before.

It stores objects, never a verdict: a cached object is linked and compared byte for byte exactly like a fresh one.
Explicit donor verification can also retain definitive declaration errors under a separate key.
Other failures, timeouts and cancelled compiles are never written. Each entry carries a SHA-256 of its contents; a
corrupt or truncated one is a miss and is removed. Size is bounded (DECOMP_OBJECT_CACHE_MB, default 1024, 0 turns
the store off) by removing the least recently used entries.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import struct
import sys
import threading
import time
from pathlib import Path

from . import compile_timing, stamped

FORMAT = 1
MAGIC = b'DDOBJ\x00\x01\n'
DIGEST_BYTES = 32
META_LENGTH = struct.Struct('>I')
DEFAULT_LIMIT_MB = 1024
MAX_ENTRY_BYTES = 4 * 1024 * 1024  # the session cache's per-entry limit
# A process sweeps on its first store, then after writing this fraction of the limit: entries from earlier runs are
# counted without scanning the folder on every compile.
SWEEP_FRACTION = 16
# A sweep leaves room, so the next stores don't start another at once. 0.9 left room for a tenth of the limit: a full
# store (708,000 entries, 1 GB) was scanned again every ~100 MB written, 44 s of the app's processor in 11 minutes.
KEEP_FRACTION = 0.6
STALE_SECONDS = 3600  # temporary files a killed writer left, and a sweep lock a killed sweeper left
# A hit marks its entry used only when it was last marked this long ago. Touching it on every hit made a deep search's
# reuses thousands of file changes a minute, each one macOS's fseventsd has to process (~440 a second in one search);
# the sweep only needs to tell entries used in the last few minutes from those left for hours.
TOUCH_SECONDS = 300
SWEEP_LOCK = '.sweep.lock'
# What the last sweep measured, for every process: one that starts (a tool worker, an autopilot worker, the permuter's)
# counts from it instead of scanning the whole store on its first store. Trusted for this long.
SWEEP_STATE = '.sweep.json'
STATE_SECONDS = 1800
_PACKAGE = Path(__file__).resolve().parent
_MEMO_LIMIT = 256

_lock = threading.Lock()
_digests = {}
_written = {}
_sizes = {}  # root -> the store's size at its last sweep, plus what this process wrote since
_sweepers = {}
_home = []


def limit_bytes() -> int:
    """The store's size limit; 0 when DECOMP_OBJECT_CACHE_MB turns it off. A value that isn't a number keeps the
    default rather than turning the store off by accident."""
    try:
        megabytes = int(os.environ.get('DECOMP_OBJECT_CACHE_MB', DEFAULT_LIMIT_MB))
    except ValueError:
        megabytes = DEFAULT_LIMIT_MB
    return max(0, megabytes) * 1024 * 1024


def directory() -> Path:
    """Beside the app's other private state in the data home, one folder per format."""
    home = os.environ.get('DECOMP_HOME')
    if not home:
        # The remembered home is a file read; once per process is enough. An entry in another home's cache after
        # the user picks a new one is still a correct entry, only in the old place.
        if not _home:
            from .app import edition
            _home.append(edition.home_dir())
        home = _home[0]
    return Path(home).expanduser() / '.decomp' / 'object-cache' / f'v{FORMAT}'


def key(cfg, session_key: bytes, mode: str, pipeline: bytes) -> bytes | None:
    """The persistent key for a compile the session cache may reuse (`session_key`), or None when the store is off
    or the compiler can't be fingerprinted beyond this process. `mode` is the sandbox the compile runs in (it decides
    the compiler's view of its folder), `pipeline` the identity of the code that writes the compiler's input."""
    if limit_bytes() <= 0:
        return None
    toolchain = _stamped_identity(cfg, mode)
    if toolchain is None:
        return None
    digest = hashlib.sha256(b'decompdecomp object cache\0')
    for part in (repr((FORMAT, mode, sys.platform, sys.version)).encode(), pipeline, session_key, toolchain):
        digest.update(len(part).to_bytes(8, 'little'))
        digest.update(part)
    return digest.digest()


_IDENTITIES = {}


def _stamped_identity(cfg, mode: str) -> bytes | None:
    """_compiler_identity, worked out again only when one of the files it reads changes (its folders' manifests
    and the command's programs, by size, modification and change time and inode). A deep search keys every compile here, and
    resolving and reading them all each time was a twelfth of the app's Python around each compile."""
    from . import toolchains
    folders = tuple(dict.fromkeys(filter(None, (*cfg.ro_paths, cfg.runtime32))))
    files = [*folders, *(os.path.join(folder, toolchains.MANIFEST) for folder in folders)]
    files += [arg for arg in cfg.cmd if os.path.isabs(arg)]
    stamps = []
    for name in files:
        try:
            st = os.stat(name)
            stamps.append((name, st.st_size, st.st_mtime_ns, st.st_ctime_ns, st.st_ino))
        except OSError:
            stamps.append((name, None))
    key = (mode, folders, tuple(cfg.cmd))
    stamps = tuple(stamps)
    with _lock:
        kept = _IDENTITIES.get(key)
    if kept is not None and kept[0] == stamps:
        return kept[1]
    value = _compiler_identity(cfg, mode)
    with _lock:
        if len(_IDENTITIES) >= 256:
            _IDENTITIES.clear()
        _IDENTITIES[key] = (stamps, value)
    return value


def _compiler_identity(cfg, mode: str) -> bytes | None:
    """What the compiler is, by content: the session key knows its programs by size and modification time, which
    is enough within one process but not for an object kept across restarts and reinstalls."""
    if mode in ('wsl', 'linux-vm'):
        # The programs run from copies inside another system, by paths this process can't read, with that system's
        # runtime. shortcut: these compile fresh in every new session; fingerprint the VM's and WSL's copies to
        # include them (ROADMAP.md, "Persistent compiled-object cache").
        return None
    from . import toolchains
    roots, parts = [], []
    for folder in dict.fromkeys(filter(None, (*cfg.ro_paths, cfg.runtime32))):
        where = Path(folder).resolve()
        manifest = where / toolchains.MANIFEST
        try:
            if manifest.is_file():
                # A pinned install: its manifest records the archives' SHA-256 and the registry entry's fingerprint.
                parts.append(('toolchain', str(where), stamped.read_bytes(manifest)))
            elif where == _PACKAGE or _PACKAGE in where.parents:
                # A driver shipped with the app (an N64 SDK's wrapper script): its folder's code, by content.
                parts.append(('app', str(where), _folder_digest(where)))
            else:
                return None  # a folder nothing pins: its programs can change without anything here noticing
        except OSError:
            return None
        roots.append(where)
    if not cfg.cmd or not os.path.isabs(cfg.cmd[0]):
        return None  # a program found on PATH: which one runs, and what it is, can change between runs
    for arg in cfg.cmd:
        if not os.path.isabs(arg) or not Path(arg).is_file():
            continue
        program = Path(arg).resolve()
        if not any(root in program.parents for root in roots) and program != Path(sys.executable).resolve():
            return None
        try:
            parts.append(('program', arg, _file_digest(program)))
        except OSError:
            return None
    if not any(kind == 'program' for kind, *_ in parts):
        return None
    return repr(parts).encode()


def _memo(signature, compute):
    with _lock:
        if signature in _digests:
            return _digests[signature]
    value = compute()
    with _lock:
        if len(_digests) >= _MEMO_LIMIT:
            _digests.clear()
        _digests[signature] = value
    return value


def _file_digest(path: Path) -> bytes:
    """A program's SHA-256, read once per process per version of the file (compilers can be tens of MB)."""
    st = path.stat()
    def compute():
        digest = hashlib.sha256()
        with open(path, 'rb') as handle:
            for block in iter(lambda: handle.read(1024 * 1024), b''):
                digest.update(block)
        return digest.digest()
    return _memo(('file', str(path), st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns), compute)


def _folder_digest(folder: Path) -> bytes:
    """The files directly in a driver's folder, by content: a driver may import its neighbours."""
    with os.scandir(folder) as entries:
        files = sorted((entry.name, entry.stat().st_size, entry.stat().st_mtime_ns)
                       for entry in entries if entry.is_file())
    def compute():
        digest = hashlib.sha256()
        for name, *_ in files:
            digest.update(name.encode() + b'\0' + (folder / name).read_bytes())
        return digest.digest()
    return _memo(('folder', str(folder), tuple(files)), compute)


def _path(entry: bytes, root: Path | None = None) -> Path:
    name = entry.hex()
    return (root or directory()) / name[:2] / name


_DECLARATION_ERROR = re.compile(
    r'^cfe: Error: (?:include/context\.h|func\.c), line \d+: '
    r'(?:redeclaration|redefinition|conflicting types?)\b', re.M)


def _donor_error_key(entry):
    return hashlib.sha256(b'donor declaration error\0' + entry).digest()


def load_donor_declaration_error(entry):
    return _load(_donor_error_key(entry), declaration_error=True)


def store_donor_declaration_error(entry, result):
    if (not result.ok and result.obj is None and _DECLARATION_ERROR.search(result.log)
            and not re.search(r'timed out|out of memory|exceeded|killed|fatal|segmentation fault', result.log, re.I)):
        _store(_donor_error_key(entry), result, metric='donor_declaration_cache_stores')


def load(entry: bytes):
    """A stored object as a new CompileResult, or None. A damaged entry is removed and is a miss."""
    return _load(entry)


def _load(entry, *, declaration_error=False):
    from .compiler import CompileResult

    metric = 'donor_declaration_cache' if declaration_error else 'object_cache'
    path = _path(entry)
    try:
        data = path.read_bytes()
    except OSError:
        compile_timing.add(metric + '_misses', 1)
        return None
    result = _decode(data)
    if result is None:
        compile_timing.add(metric + '_corrupt', 1)
        compile_timing.add(metric + '_misses', 1)
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass  # (Windows: another process still reads it; a later miss removes it)
        return None
    try:
        if time.time() - path.stat().st_mtime > TOUCH_SECONDS:
            os.utime(path)  # most recently used: what the sweep keeps
    except OSError:
        pass
    obj, log, language = result
    if declaration_error and (obj or not _DECLARATION_ERROR.search(log)):
        return None
    compile_timing.add(metric + '_hits', 1)
    if declaration_error:
        return CompileResult(False, None, log, language)
    return CompileResult(True, obj, log, language)


def _decode(data: bytes):
    header = len(MAGIC) + DIGEST_BYTES
    if len(data) < header + META_LENGTH.size or not data.startswith(MAGIC):
        return None
    payload = data[header:]
    if hashlib.sha256(payload).digest() != data[len(MAGIC):header]:
        return None
    (length,) = META_LENGTH.unpack_from(payload)
    try:
        meta = json.loads(payload[META_LENGTH.size:META_LENGTH.size + length])
        return payload[META_LENGTH.size + length:], str(meta['log']), str(meta['language'])
    except (ValueError, KeyError, TypeError):
        return None


def _encode(result) -> bytes:
    meta = json.dumps({'log': result.log, 'language': result.language}).encode()
    payload = META_LENGTH.pack(len(meta)) + meta + (result.obj or b'')
    return MAGIC + hashlib.sha256(payload).digest() + payload


def store(entry: bytes, result) -> None:
    """Keep a successful compile's object. Written whole or not at all (a file beside it, then os.replace), so
    another process reads the old entry, the new one or none, never half. A failure to write never fails a compile."""
    if result.ok and result.obj is not None:
        _store(entry, result)


def _store(entry, result, *, metric='object_cache_stores'):
    limit = limit_bytes()
    if not limit:
        return
    data = _encode(result)
    if len(data) > MAX_ENTRY_BYTES or len(data) > limit // 8:
        return
    path = _path(entry)
    if path.exists():
        return  # (another worker of the same search stored the same object)
    root = path.parent.parent
    tmp = path.with_name(f'.{path.name}.{os.getpid()}.{threading.get_ident()}.tmp')
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_bytes(data)
        os.replace(tmp, path)
    except OSError as error:
        logging.getLogger('decompdecomp').debug('the compiled-object cache could not store an object: %s', error)
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        return
    compile_timing.add(metric, 1)
    _schedule_sweep(root, limit, len(data))


def _schedule_sweep(root: Path, limit: int, size: int) -> None:
    # A sweep stats every entry: 675,000 files in a busy home, ~5 s of the app's processor, every 64 MB written,
    # though the store was within its limit and nothing was removed. Once a sweep has measured the store, the next is
    # due when this process's writes could take it over the limit, or after it wrote a whole limit's worth (other
    # processes write to it too).
    with _lock:
        if root not in _sizes and (measured := _measured(root)) is not None:
            _sizes[root], _written[root] = measured, 0  # (a sweep's count from another process, or an earlier run)
        written = _written.get(root)
        _written[root] = (written or 0) + size
        known = _sizes.get(root)
        if known is not None:
            _sizes[root] = known + size
        due = (written is None or _written[root] >= limit if known is not None and known + size < limit
               else written is None or _written[root] >= limit // SWEEP_FRACTION)
        running = _sweepers.get(root)
        if not due or (running is not None and running.is_alive()):
            return
        _written[root] = 0
        thread = _sweepers[root] = threading.Thread(target=sweep, args=(root, limit), daemon=True,
                                                    name='object-cache-sweep')
    # In the background: a sweep scans the whole store, which no compile should wait for.
    thread.start()


def wait_for_sweeps(timeout: float = 30) -> None:
    """Let running sweeps finish (tests, and a benchmark that reports the store's size)."""
    with _lock:
        threads = list(_sweepers.values())
    for thread in threads:
        thread.join(timeout)


def sweep(root: Path | None = None, limit: int | None = None) -> int:
    """Remove the least recently used entries until the store is within its limit, and what killed writers left.
    One process sweeps at a time (a lock file); the others skip. Returns how many entries were removed."""
    root = root or directory()
    limit = limit_bytes() if limit is None else limit
    lock = root / SWEEP_LOCK
    try:
        root.mkdir(parents=True, exist_ok=True)
        try:
            descriptor = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            if time.time() - lock.stat().st_mtime < STALE_SECONDS:
                return 0
            lock.unlink(missing_ok=True)  # a sweeper that was killed
            descriptor = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.close(descriptor)
    except OSError:
        return 0  # (another process took it between the two steps, or the folder is unavailable)
    try:
        return _remove_oldest(root, limit)
    finally:
        try:
            lock.unlink(missing_ok=True)
        except OSError:
            pass


def _remove_oldest(root: Path, limit: int) -> int:
    entries, total, now = [], 0, time.time()
    with os.scandir(root) as shards:
        for shard in shards:
            if not shard.is_dir(follow_symlinks=False):
                continue
            with os.scandir(shard.path) as files:
                for item in files:
                    try:
                        st = item.stat(follow_symlinks=False)
                    except OSError:
                        continue  # (removed meanwhile)
                    if item.name.startswith('.'):
                        if item.name.endswith('.tmp') and now - st.st_mtime > STALE_SECONDS:
                            _remove(item.path)
                        continue
                    entries.append((st.st_mtime_ns, st.st_size, item.path))
                    total += st.st_size
    removed = 0
    if total > limit:
        entries.sort()
        target = int(limit * KEEP_FRACTION)
        for _, size, path in entries:
            if total <= target:
                break
            if _remove(path):
                removed += 1
            total -= size
    if removed:
        compile_timing.add('object_cache_evictions', removed)
    with _lock:
        _sizes[root] = total
    try:
        state = root / SWEEP_STATE
        tmp = state.with_name(f'{SWEEP_STATE}.{os.getpid()}.tmp')
        tmp.write_text(json.dumps({'total': total, 'at': time.time()}))
        os.replace(tmp, state)
    except OSError:
        pass
    return removed


def _measured(root: Path) -> int | None:
    """The store's size as the last sweep left it, when that was recent."""
    try:
        state = json.loads((root / SWEEP_STATE).read_text())
        total, at = int(state['total']), float(state['at'])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return total if 0 <= time.time() - at < STATE_SECONDS else None


def _remove(path) -> bool:
    try:
        os.unlink(path)
        return True
    except OSError:
        return False  # (gone already, or open in another process on Windows)
