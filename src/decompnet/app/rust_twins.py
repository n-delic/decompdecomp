"""Run the hand-wired repair modules on their Rust twins, where a twin was checked to give the same answer.

The draft pass calls about 700 decomp-repair modules by hand (`module.variants(...)` in draft_repairs and friends). Only the
registry's path asked their Rust twins, and only for twins the library had stamped against its Python, so a proposal worker
ran nearly every hand-wired module in Python. That costs most where it hurts: a Python module with a backtracking regular
expression can run until the family cap (two minutes) on one function, and does so again on every request for that function.
On 90 open functions of 15 MIPS games, `example_lifetime_repairs` spent 120 of a pass's 170 seconds on one function that its
Rust twin answers in 0.07 s.

`rust_twins.json` lists the twins whose Rust answer equalled the Python one on every recorded call (tools/verify_rust_twins.py
makes it from a sample of the user's own open functions; the file keeps no game data), each with the SHA-256 of the Python file
it was checked against, so a library bump drops the twins until they are checked again. Every listed twin is marked `route` and
runs in Rust always: what decides is that the answer is the same, not the speed (the library's Rust is optimised on its own
schedule; before, only twins no more than 25% slower than their Python were routed). A twin without `route` (an older table)
runs in Rust only for the rest of the process once its Python family has been cut off (`rescue`, from repair_generation): one
cut-off, not one per request. Whatever the Rust hands back (`ni`, a panic) runs in Python, as before.
DECOMP_RUST_TWINS=0 turns it off.

Most hand-wired modules were never called by a sample of real functions (a gate lets only some functions through, and the `measured_*`
and other diff-gated ones need the rows of a compile the draft pass never makes), so a sample alone could not check them. The verifier
now also calls each module directly on every sampled function and replays the library's recorded corpus (inputs where a repair
fires) with seeded edits of it, each answered by the installed Python and by the Rust; a twin checked that way carries
`"evidence": "corpus"` in the table. A module whose last argument is a callback is routed only for the calls that send data: `resolve`
as `None` (a symbol table in the library's own shape is read by the Rust, a Python callable is not carried, so those calls run in
Python), and `generate` (macro_repairs) and `read_data` are callbacks the Rust cannot take, so those stay Python.

`prefetch`, at the start of each spelling of the draft pass, asks all the Rust-run twins at once (decomp-repair's
`decomprepair_dispatch_many`, 0.6.743 and later) on the library's threads; the calls the pass then makes with the same
arguments (98% of them on that sample) take the answer from there. It cut the 90-function sample from 33.6 s to 32.1 s.
Routing every checked twin through it was slower (47 s) when the Rust was slower per call than CPython; the table now routes
every twin that answers the same, whatever its speed. With an older library it does nothing."""
import functools
import hashlib
import inspect
import json
import logging
import os
import sys
import threading
from contextlib import contextmanager
from pathlib import Path

log = logging.getLogger(__name__)
TABLE = Path(__file__).with_name('rust_twins.json')
PREFIX = 'decomprepair.'
_LOCK = threading.Lock()
_installed = set()
_rescued = set()
_signatures = {}   # module: its Python `variants` signature, for the twins installed here
_prefetched = threading.local()   # .answers: {(module, encoded args): answer} from the last `prefetch` on this thread
THREADS = max(1, int(os.environ.get('DECOMP_REPAIR_BATCH_THREADS') or min(4, os.cpu_count() or 1)))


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


def ordered(signature, bound):
    """The arguments of a bound call in the signature's order, keyword-only ones included: the library's `dispatch` reads
    its arguments by position in the order the Python `variants` declares them (`language`, `int_bits` after `header`)."""
    return tuple(bound.arguments[name] for name in signature.parameters)


def bind_context(signature, context, overrides=None):
    """Bind `signature` from `context` (with per-twin `overrides` taking precedence), or return None if a required arg is missing."""
    args = []
    for parameter in signature.parameters.values():
        if overrides and parameter.name in overrides:
            args.append(overrides[parameter.name])
        elif parameter.name in context:
            args.append(context[parameter.name])
        elif parameter.default is not inspect.Parameter.empty:
            args.append(parameter.default)
        else:
            return None
    return args


def _wrap(name, function, route):
    try:
        signature = inspect.signature(function)
    except (TypeError, ValueError):
        return None
    if any(p.kind not in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD, p.KEYWORD_ONLY) for p in signature.parameters.values()):
        return None
    call = f'{name}.variants'

    def _prefetched_hit(*args, **kwargs):
        if not (route or name in _rescued):
            return NotImplemented
        by_name = getattr(_prefetched, 'by_name', None)
        if by_name and name in by_name:
            expected, answer = by_name[name]
            if not kwargs and len(args) == len(expected) and (args == expected or _norm_wire(args) == expected):
                return answer
            try:
                bound = signature.bind(*args, **kwargs)
            except TypeError:
                return NotImplemented
            bound.apply_defaults()
            wire = ordered(signature, bound)
            if wire == expected or _norm_wire(wire) == expected:
                return answer
        return NotImplemented

    @functools.wraps(function)
    def variants(*args, **kwargs):
        if route or name in _rescued:
            hit = _prefetched_hit(*args, **kwargs)
            if hit is not NotImplemented:
                return hit
            core = _core()
            try:
                bound = signature.bind(*args, **kwargs)
            except TypeError:
                return function(*args, **kwargs)
            bound.apply_defaults()
            wire = ordered(signature, bound)
            answer = _ready(name, wire)
            if answer is NotImplemented and core is not None:
                answer = core.call(call, *wire)
            if answer is not NotImplemented:
                return answer
        return function(*args, **kwargs)

    variants.rust_twin = name
    variants._prefetched_hit = _prefetched_hit
    _signatures[name] = signature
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


def _norm_wire(args):
    return tuple(tuple(value) if isinstance(value, list) else value for value in args)


def _ready(name, args):
    """The answer `prefetch` already has for this exact call, or NotImplemented."""
    by_name = getattr(_prefetched, 'by_name', None)
    if by_name and name in by_name:
        expected, answer = by_name[name]
        if args == expected or _norm_wire(args) == expected:
            return answer
    answers = getattr(_prefetched, 'answers', None)
    if not answers:
        return NotImplemented
    try:
        key = (name, _encode(args))
    except TypeError:
        return NotImplemented
    return answers.get(key, NotImplemented)


@contextmanager
def prefetched(answers_by_name, overrides=None, **context):
    """Temporarily serve prefetched twin answers (from rust-deep-lanes) for `context`, restoring prior state on exit."""
    previous_answers = getattr(_prefetched, 'answers', None)
    previous_by_name = getattr(_prefetched, 'by_name', None)
    by_name = {}
    for name, value in (answers_by_name or {}).items():
        signature = _signatures.get(name)
        if signature is None:
            continue
        args = bind_context(signature, context, overrides.get(name) if overrides else None)
        if args is not None:
            by_name[name] = (_norm_wire(args), value)
    _prefetched.answers = {}
    _prefetched.by_name = by_name
    try:
        yield len(by_name)
    finally:
        _prefetched.answers = previous_answers
        _prefetched.by_name = previous_by_name


def _encode(args):
    from decomprepair import _rust_core
    return '\t'.join(_rust_core._enc(value) for value in args)


@functools.lru_cache(maxsize=1)
def _many():
    """The library's `decomprepair_dispatch_many` (decomp-repair 0.6.742 and later), or None."""
    import ctypes
    core = _core()
    path = core._find_library() if core is not None else None
    if path is None:
        return None
    try:
        lib = ctypes.CDLL(str(path))
        run, free = lib.decomprepair_dispatch_many, lib.decomprepair_free
    except (OSError, AttributeError):
        return None
    run.argtypes = [ctypes.c_char_p, ctypes.c_size_t, ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
    run.restype = ctypes.POINTER(ctypes.c_uint8)
    free.argtypes = [ctypes.POINTER(ctypes.c_uint8), ctypes.c_size_t]
    free.restype = None
    return run, free


def _split(raw):
    out, at = [], 0
    while at < len(raw):
        newline = raw.index(b'\n', at)
        length = int(raw[at:newline])
        out.append(raw[newline + 1:newline + 1 + length].decode('utf-8'))
        at = newline + 1 + length
    return out


def prefetch(**context):
    """Ask every Rust-run twin for `context` (source, name and what else the pass has: header, arch, asm, flags) in one
    library call on THREADS workers, holding no interpreter lock, instead of one call each as the pass reaches them. The pass
    then calls the modules as always; a call whose arguments are exactly the prefetched ones is answered from here, any other
    goes to the library alone. Replaces the previous prefetch on this thread. Returns how many calls were prefetched."""
    _prefetched.answers = {}
    many = _many()
    if many is None or 'source' not in context or 'name' not in context:
        return 0
    from decomprepair import _rust_core
    keys, lines = [], []
    for name, signature in list(_signatures.items()):
        if not (_table().get(name, {}).get('route') or name in _rescued):
            continue
        args = []
        for parameter in signature.parameters.values():
            if parameter.name in context:
                args.append(context[parameter.name])
            elif parameter.default is not inspect.Parameter.empty:
                args.append(parameter.default)
            else:
                break
        else:
            try:
                encoded = _encode(args)
            except TypeError:
                continue
            keys.append((name, encoded))
            lines.append(f'{name}.variants\t{encoded}')
    if not lines:
        return 0
    import ctypes
    run, free = many
    body = '\n'.join(lines).encode('utf-8')
    size = ctypes.c_size_t(0)
    pointer = run(body, len(body), THREADS, ctypes.byref(size))
    if not pointer:
        return 0
    try:
        answers = _split(ctypes.string_at(pointer, size.value))
    finally:
        free(pointer, size.value)
    if len(answers) != len(keys):
        return 0
    ready = {}
    for key, raw in zip(keys, answers):
        if raw != 'ni':
            try:
                ready[key] = _rust_core._dec(raw)
            except ValueError:
                continue
    _prefetched.answers = ready
    return len(ready)


def forget():
    """Drop this thread's prefetched answers (they belong to one source)."""
    _prefetched.answers = {}
    _prefetched.by_name = None
