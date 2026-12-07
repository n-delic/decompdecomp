"""Proposal calls answered by the Rust lane process instead of the Python proposal worker (default on, `DECOMP_RUST_GENERATE`).

The proposal worker (deep_proposal_worker.py) runs two kinds of request: a draft pass (`draft_repairs.variants`, hundreds of
hand-ordered families, some of them still app-side Python) and a list of library calls (`generation_calls.library`: the Deep
Permuter's local lane, `decomprepair.<module>.<function>` and `decomprepair.registry.run` of every declared repair). Only the second
is routed here, and only its calls that the worker itself would answer with decomp-repair's Rust core:
- a hand-wired module whose `variants` is a checked Rust twin (rust_twins.py, `route`): sent with its arguments bound the way the
  twin's wrapper binds them, so the library gets the very call the worker would make;
- `registry.run` of a declared repair (not a JSON rule): the request the draft pass's `repair_batch.serve` already sends the library
  for the same repairs. With `DECOMP_RUST_GENERATE_DECLARED=twins` only the declared repairs whose Python `variants` is itself a
  Rust twin or Rust-only go (the worker runs the rest in Python, so their answers may differ where a twin was never checked).
Everything else (app-side families, callbacks to the project, a draft pass) stays with the Python worker, which is also asked
for any call the Rust answered `unsupported`; the answers are merged back in the request's order.

`DECOMP_RUST_GENERATE`: `on` (default), `off` (`0`/`false`/`no`: keep in Python), `parity` (route and also run the whole request
in Python, return the Python answer, and count and log every call whose answers differ: `stats()`)."""
import json
import logging
import os
import threading
from collections import Counter
from importlib import import_module

log = logging.getLogger('decompdecomp')
DISABLED = ('0', 'off', 'false', 'no')
TIMEOUT = float(os.environ.get('DECOMP_RUST_GENERATE_SECONDS') or 300)
STATS = Counter()
_LOCK = threading.Lock()
_INSIDE = threading.local()  # set while the Python remainder of a routed request runs (it is not routed again)


def mode():
    value = os.environ.get('DECOMP_RUST_GENERATE', '').strip().lower()
    if value in DISABLED:
        return ''
    return 'parity' if value == 'parity' else 'on'


def stats():
    with _LOCK:
        return dict(STATS)


def _count(**values):
    with _LOCK:
        STATS.update(values)


def _jsonable(value):
    """`value` as the library's wire format sees it (decomprepair._rust_core._enc), in JSON; ValueError for what it can't carry."""
    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, (bytes, bytearray)):
        return list(value)
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    if isinstance(value, dict):
        return [[_jsonable(key), _jsonable(item)] for key, item in value.items()]  # (the wire's dict: pairs, in order)
    if isinstance(value, (set, frozenset)):
        return _jsonable(sorted(value))
    raise ValueError(type(value).__name__)  # (a float: the wire has none, the twin's wrapper runs the Python)


def _declared_all():
    return os.environ.get('DECOMP_RUST_GENERATE_DECLARED', '').strip().lower() != 'twins'


def resolve(name, args, kwargs):
    """The Rust call the worker would make for library call `name(*args, **kwargs)`, or None when it would run Python."""
    if kwargs.pop('_callbacks', None):
        return None
    if name == 'decomprepair.registry.run':
        from decomprepair import registry
        repair = registry.get(args[0]) if len(args) == 1 and isinstance(args[0], str) else None
        if repair is None or getattr(repair, 'rule', False) or not any(repair.runs_in(lane) for lane in ('draft', 'beam', 'local')):
            return None
        function = repair.function()
        if not _declared_all() and not (getattr(function, 'rust_twin', None) or getattr(repair, 'rust_only', False)):
            return None
        try:
            context = {key: value if key == 'words' else _jsonable(value) for key, value in kwargs.items()}
            json.dumps(context)
        except (ValueError, TypeError):
            return None
        return {'kind': 'run', 'module': args[0], 'context': context}
    from . import generation_calls, rust_twins
    try:
        module, function_name = generation_calls._target(name)
    except ValueError:
        return None
    if not module.startswith(rust_twins.PREFIX) or function_name != 'variants' or rust_twins._core() is None:
        return None
    try:
        function = getattr(import_module(module), function_name, None)
    except ImportError:
        return None
    twin = getattr(function, 'rust_twin', None)
    signature = rust_twins._signatures.get(twin)
    if not twin or signature is None or not rust_twins._table().get(twin, {}).get('route'):
        return None
    kwargs = {key: tuple(value) if key in ('flags', 'jump_tables') and isinstance(value, list) else value
              for key, value in kwargs.items()}  # (as generation_calls.serve hands them over)
    try:
        bound = signature.bind(*args, **kwargs)
        bound.apply_defaults()
        wire = _jsonable(rust_twins.ordered(signature, bound))
    except (TypeError, ValueError):
        return None
    return {'kind': 'dispatch', 'name': f'{twin}.variants', 'args': wire}


def plan(request):
    """(calls, kwargs, single, {index: Rust call}) of a worker request (its JSON bytes), or None when nothing in it is routed."""
    if isinstance(request, (bytes, bytearray)):
        if b'"_call"' not in request:
            return None
    elif isinstance(request, str):
        if '"_call"' not in request:
            return None
    else:
        return None
    try:
        args, kwargs = json.loads(request)
    except (ValueError, TypeError):
        return None
    if not isinstance(kwargs, dict):
        return None
    call = kwargs.get('_call')
    if not call or kwargs.get('_generation') is not None:
        return None
    single = call != 'batch'
    if not single and not isinstance(args, list):
        return None
    try:
        calls = [[call, args, {key: value for key, value in kwargs.items() if not key.startswith('_') or key == '_callbacks'}]] if single \
            else [list(item) + [{}] * (3 - len(item)) for item in args]
        from . import draft_repairs  # noqa: F401  (installs the Rust twins as the worker does)
        routed = {index: rust for index, (name, call_args, call_kwargs) in enumerate(calls)
                  if (rust := resolve(name, list(call_args), dict(call_kwargs))) is not None}
    except Exception as error:  # noqa: BLE001 (routing is optional: the worker answers as before)
        log.info('Rust proposal routing skipped a request: %s', error)
        return None
    return (calls, kwargs, single, routed) if routed else None


def _library():
    try:
        from decomprepair import _rust_core
        path = _rust_core._find_library()
    except (ImportError, AttributeError, OSError):
        return None
    return str(path) if path else None


def _ask(routed, check):
    """{index: value} the lane process answered of `routed`, or None when there is no lane process that can."""
    from . import rust_permuter
    library = _library()
    server = rust_permuter.generate_server() if library else None
    if server is None:
        return None
    indices = list(routed)
    reply = server.generate({'calls': [routed[index] for index in indices], 'lib': library}, check, TIMEOUT)
    results = (reply or {}).get('results')
    if not isinstance(results, list) or len(results) != len(indices):
        if reply and reply.get('unsupported'):
            log.info('Rust proposal generation unsupported: %s', reply['unsupported'])
        return None
    answered = {index: result['value'] for index, result in zip(indices, results)
                if isinstance(result, dict) and isinstance(result.get('value'), list)}
    _count(rust_calls=len(answered), rust_unsupported=len(indices) - len(answered), rust_ms=int(reply.get('ms') or 0))
    return answered


def _result(value):
    return {'candidates': [], 'timings': {}, 'aliases': [], 'value': value}


def route(request, run, check):
    """The worker's answer to `request` with its Rust calls answered by the lane process, or None (the caller asks the worker as
    always). `run(request)` asks the Python worker (for what is left over, or the whole request in parity mode)."""
    current = mode()
    if not current or getattr(_INSIDE, 'active', False):
        return None
    planned = plan(request)
    if planned is None:
        return None
    calls, kwargs, single, routed = planned
    answered = _ask(routed, check)
    if not answered:
        return None
    _INSIDE.active = True
    try:
        if current == 'parity':
            python = run(request)
            values = [python.get('value')] if single else list(python.get('value') or ())
            differences = [index for index, value in answered.items() if index >= len(values) or values[index] != value]
            _count(parity_requests=1, parity_calls=len(answered), parity_differences=len(differences),
                   python_calls=len(calls) - len(answered))
            for index in differences[:5]:
                log.warning('Rust proposal call %s differs from the Python worker (%s)', calls[index][0],
                            (calls[index][1][:1] if calls[index][0].endswith('registry.run') else ''))
            return python
        if single:
            _count(python_calls=0)
            return _result(answered[0])
        rest = [index for index in range(len(calls)) if index not in answered]
        merged = [None] * len(calls)
        for index, value in answered.items():
            merged[index] = value
        if rest:
            remainder = json.dumps([[calls[index] for index in rest], {**kwargs, '_call': 'batch'}], ensure_ascii=False).encode()
            for index, value in zip(rest, run(remainder).get('value') or ()):
                merged[index] = value
        _count(python_calls=len(rest))
        return _result(merged)
    finally:
        _INSIDE.active = False
