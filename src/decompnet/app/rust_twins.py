"""Run the hand-wired repair modules on their Rust twins, where a twin was checked to give the same answer.

The draft pass calls about 700 decomp-repair modules by hand (`module.variants(...)` in draft_repairs and friends). Only the
registry's path asked their Rust twins, and only for twins the library had stamped against its Python, so a proposal worker
ran nearly every hand-wired module in Python. That costs most where it hurts: a Python module with a backtracking regular
expression can run until the family cap (two minutes) on one function, and does so again on every request for that function.
On 90 open functions of 15 MIPS games, `example_lifetime_repairs` spent 120 of a pass's 170 seconds on one function that its
Rust twin answers in 0.07 s.

`rust_twins.json` lists the twins whose Rust answer equalled the Python one on every recorded call (tools/verify_rust_twins.py
makes it from a sample of the user's own open functions; the file keeps no game data), each with the SHA-256 of the Python file
it was checked against, so a library bump drops the twins until they are checked again. A twin marked `route` runs in Rust
always (its Rust was no more than 25% slower on the sample, faster overall). The others run in Rust only for the rest of the
process once their Python family has been cut off (`rescue`, from repair_generation): one cut-off, not one per request.
Whatever the Rust hands back (`ni`, a panic) runs in Python, as before. DECOMP_RUST_TWINS=0 turns it off."""
import functools
import hashlib
import inspect
import json
import logging
import os
import sys
import threading
from pathlib import Path

log = logging.getLogger(__name__)
TABLE = Path(__file__).with_name('rust_twins.json')
PREFIX = 'decomprepair.'
_LOCK = threading.Lock()
_installed = set()
_rescued = set()


@functools.lru_cache(maxsize=1)
def _table():
    try:
        return json.loads(TABLE.read_text(encoding='utf-8')).get('twins', {})
    except (OSError, ValueError):
        return {}


@functools.lru_cache(maxsize=1)
def _core():
    if os.environ.get('DECOMP_RUST_TWINS') == '0':
        return None
    try:
        from decomprepair import _rust_core
    except ImportError:
        return None
    return _rust_core if _rust_core.available() else None


def _current(module, expected):
    try:
        return hashlib.sha256(Path(module.__file__).read_bytes()).hexdigest() == expected
    except (OSError, TypeError, AttributeError):
        return False


def _wrap(name, function, route):
    try:
        signature = inspect.signature(function)
    except (TypeError, ValueError):
        return None
    if any(p.kind not in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD) for p in signature.parameters.values()):
        return None
    call = f'{name}.variants'

    @functools.wraps(function)
    def variants(*args, **kwargs):
        if route or name in _rescued:
            core = _core()
            try:
                bound = signature.bind(*args, **kwargs)
            except TypeError:
                return function(*args, **kwargs)
            bound.apply_defaults()
            answer = core.call(call, *bound.args) if core is not None else NotImplemented
            if answer is not NotImplemented:
                return answer
        return function(*args, **kwargs)

    variants.rust_twin = name
    return variants


def install():
    """Wrap the `variants` of every listed twin loaded now. Safe to call again: modules imported since are wrapped then."""
    if _core() is None:
        return 0
    table = _table()
    count = 0
    with _LOCK:
        for key, module in list(sys.modules.items()):
            name = key[len(PREFIX):] if key.startswith(PREFIX) else None
            if name is None or name in _installed or name not in table:
                continue
            function = getattr(module, 'variants', None)
            if not callable(function) or getattr(function, 'rust_twin', None):
                continue
            _installed.add(name)
            if not _current(module, table[name].get('sha256')):
                continue
            wrapped = _wrap(name, function, bool(table[name].get('route')))
            if wrapped is not None:
                module.variants = wrapped
                count += 1
    return count


def rescue(module_name):
    """After `module_name`'s Python family was cut off, run it on its Rust twin for the rest of this process (if it has one)."""
    name = module_name[len(PREFIX):] if module_name.startswith(PREFIX) else module_name
    if name in _table() and name not in _rescued:
        _rescued.add(name)
        log.warning('%s runs on its Rust twin from now on in this process: its Python was cut off.', name)
        return True
    return False
