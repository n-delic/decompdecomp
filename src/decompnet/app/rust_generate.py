"""Proposal calls answered by the Rust lane process instead of the Python proposal worker (default on, `DECOMP_RUST_GENERATE`).

The proposal worker (deep_proposal_worker.py) runs three kinds of request that are routed here:
1. A list of library calls (`generation_calls.library`: the Deep Permuter's local lane, `decomprepair.<module>.<function>` and
   `decomprepair.registry.run` of every declared repair):
   - a hand-wired module whose `variants` is a checked Rust twin (rust_twins.py, `route`): sent with its arguments bound the way
     the twin's wrapper binds them, so the library gets the very call the worker would make;
   - `registry.run` of a declared repair (not a JSON rule): the request the draft pass's `repair_batch.serve` already sends the
     library for the same repairs. With `DECOMP_RUST_GENERATE_DECLARED=twins` only the declared repairs whose Python `variants` is
     itself a Rust twin or Rust-only go.
2. `diff_gated_repairs.proposals`:
   - all gated MIPS toolchains covered by the library's Rust router (KMC GCC `gcc-2.7.2-kmc`, IDO 7.1, EGCS, IDO 5.3)
     with no callbacks (with or without `jump_tables`) are answered directly by Rust (`diff_gated_repairs.proposals`,
     prepending `targeted_switch_labels.variants` in-process when `jump_tables` is set) with zero Python worker spawned
     (falling back to `kmc_library_blocks` / `measured_prefix` on older repair libraries);
   - KMC GCC (`gcc-2.7.2-kmc`) with `symbols` only (no `resolve`/`read_data`) offloads blocks 0-2 in one Rust call
     (`diff_gated_repairs.kmc_library_blocks`) and passes `[b0, b1, b2, None]` as `_kmc_library_done`;
   - KMC GCC with `read_data` (and no `resolve` callback) offloads `_measured_prefix` (`diff_gated_repairs.measured_prefix`)
     and passes `_measured_prefix_done` to the Python worker.
3. A draft pass (`draft_repairs.variants`, sent without `_call`):
   - all routed Rust twins and declared repairs (for both raw and `m2c_spelling.plain` spellings, respecting `_partition`,
     `_skip_stages`, `_generation` families, `callees`, `entry_scope`, `DRAFT_TWIN_OVERRIDES` and `#` directives) are
     answered in one shared-context batch by `rust-deep-lanes` and passed to the Python worker (`_rust_draft`,
     splice-encoded, including the `m2c_spelling.plain` splice), eliminating `ctypes` FFI calls, `SIGALRM` syscalls on
     prefetched lookups, and thread spawning inside `py-deep-proposals` workers while keeping exact ordering, labels,
     aliases, timings and Python-only stages.

`DECOMP_RUST_GENERATE`: `on` (default), `off` (`0`/`false`/`no`: keep in Python), `parity` (route and also run the whole request
in Python, return the Python answer, and count and log every difference: `stats()`)."""
import hashlib
import json
import logging
import os
import re
import sys
import threading
import time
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
        from . import native_library
        path = native_library.engine_library()
        if path:
            return str(path)
    except Exception:  # noqa: BLE001
        pass
    try:
        from decomprepair import _rust_core
        path = _rust_core._find_library()
    except (ImportError, AttributeError, OSError):
        return None
    return str(path) if path else None


def _compact_payload(calls, library):
    """Deduplicate repeated `run` contexts and large `dispatch` argument values into shared tables for `deep_generate.rs`."""
    if len(calls) < 2:
        return {'calls': calls, 'lib': library}
    contexts, ctx_index = [], {}
    values, val_index = [], {}
    out = []
    for call in calls:
        kind = call.get('kind')
        if kind == 'run' and isinstance(call.get('context'), dict):
            ctx = call['context']
            key = tuple(sorted((k, ('s', id(v)) if isinstance(v, str) else ('j', json.dumps(v, sort_keys=True)))
                               for k, v in ctx.items()))
            at = ctx_index.get(key)
            if at is None:
                at = ctx_index[key] = len(contexts)
                contexts.append(ctx)
            out.append({'kind': 'run', 'module': call['module'], 'context': at})
        elif kind == 'dispatch' and isinstance(call.get('args'), list):
            compacted_args = []
            for arg in call['args']:
                if isinstance(arg, str) and len(arg) >= 64:
                    vkey = ('s', id(arg))
                    at = val_index.get(vkey)
                    if at is None:
                        at = val_index[vkey] = len(values)
                        values.append(arg)
                    compacted_args.append({'$ref': at})
                else:
                    compacted_args.append(arg)
            out.append({'kind': 'dispatch', 'name': call['name'], 'args': compacted_args})
        else:
            out.append(call)
    payload = {'calls': out, 'lib': library}
    if contexts:
        payload['contexts'] = contexts
    if values:
        payload['values'] = values
    return payload


def _ask(routed, check):
    """{index: value} the lane process answered of `routed`, or None when there is no lane process that can."""
    from . import rust_permuter
    library = _library()
    server = rust_permuter.generate_server() if library else None
    if server is None:
        return None
    indices = list(routed)
    payload = _compact_payload([routed[index] for index in indices], library)
    reply = server.generate(payload, check, TIMEOUT)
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


def _partition_keeps(partition, stage):
    if not partition:
        return True
    index, count = partition
    return int.from_bytes(hashlib.sha256(stage.encode()).digest()[:4], 'big') % count == index


def plan_diff_gated(request):
    """(args, kwargs, full, rust_call) for a `diff_gated_repairs.proposals` request, or None when it cannot be routed."""
    if isinstance(request, (bytes, bytearray)):
        if b'"diff_gated_repairs.proposals"' not in request:
            return None
    elif isinstance(request, str):
        if '"diff_gated_repairs.proposals"' not in request:
            return None
    else:
        return None
    try:
        args, kwargs = json.loads(request)
    except (ValueError, TypeError):
        return None
    if (not isinstance(args, list) or len(args) < 7 or not isinstance(kwargs, dict)
            or kwargs.get('_call') != 'diff_gated_repairs.proposals' or kwargs.get('_generation') is not None
            or '_measured_prefix_done' in kwargs or '_kmc_library_done' in kwargs):
        return None
    source, name, header, arch, toolchain, rows, asm = args[:7]
    if (arch != 'mips' or not isinstance(toolchain, str)
            or not toolchain.startswith(('gcc-2.7.2-kmc', 'gcc-egcs', 'ido-5.3', 'ido-7.1'))
            or not isinstance(rows, list) or not rows):
        return None
    callbacks = set(kwargs.get('_callbacks') or ())
    flags = list(kwargs.get('flags') or ())
    try:
        wire_args = _jsonable([source, name, header, arch, toolchain, rows, asm or '', flags])
    except ValueError:
        return None
    if not callbacks:
        if toolchain.startswith('gcc-2.7.2-kmc'):
            from ..compiler import MAX_SOURCE_BYTES
            full_args = wire_args + [MAX_SOURCE_BYTES, bool(kwargs.get('big_endian', False))]
            return args, kwargs, True, {'kind': 'dispatch', 'name': 'diff_gated_repairs.proposals', 'args': full_args}
        return args, kwargs, True, {'kind': 'dispatch', 'name': 'diff_gated_repairs.proposals', 'args': wire_args}
    if toolchain.startswith('gcc-2.7.2-kmc') and callbacks == {'symbols'}:
        from ..compiler import MAX_SOURCE_BYTES
        block_args = wire_args + [MAX_SOURCE_BYTES, bool(kwargs.get('big_endian', False))]
        return args, kwargs, False, {'kind': 'dispatch', 'name': 'diff_gated_repairs.kmc_library_blocks', 'args': block_args}
    if 'resolve' not in callbacks and toolchain.startswith('gcc-2.7.2-kmc'):
        return args, kwargs, False, {'kind': 'dispatch', 'name': 'diff_gated_repairs.measured_prefix', 'args': wire_args}
    return None


def _route_diff_gated(request, run, check, current):
    planned = plan_diff_gated(request)
    if planned is None:
        return None
    args, kwargs, full, rust_call = planned
    answered = _ask({0: rust_call}, check)
    if (not answered or 0 not in answered) and rust_call['name'] == 'diff_gated_repairs.proposals' and args[4].startswith('gcc-2.7.2-kmc'):
        # Older repair libraries without full KMC GCC `proposals` still have `kmc_library_blocks`.
        full = False
        rust_call = {'kind': 'dispatch', 'name': 'diff_gated_repairs.kmc_library_blocks', 'args': rust_call['args']}
        answered = _ask({0: rust_call}, check)
    if (not answered or 0 not in answered) and rust_call['name'] == 'diff_gated_repairs.kmc_library_blocks':
        # Older repair libraries without `kmc_library_blocks` still have `measured_prefix`.
        rust_call = {'kind': 'dispatch', 'name': 'diff_gated_repairs.measured_prefix', 'args': rust_call['args'][:8]}
        answered = _ask({0: rust_call}, check)
    if not answered or 0 not in answered:
        return None
    value = answered[0]
    kw_key = '_kmc_library_done' if rust_call['name'] == 'diff_gated_repairs.kmc_library_blocks' else '_measured_prefix_done'
    if not full and kw_key == '_kmc_library_done':
        if not (isinstance(value, list) and len(value) == 4):
            return None
        if 'symbols' in (kwargs.get('_callbacks') or ()):
            value = [value[0], value[1], value[2], None]
    if full:
        jump_tables = args[7] if len(args) > 7 else kwargs.get('jump_tables', ())
        if jump_tables:
            from decomprepair import targeted_switch_labels
            prefix = [[family, text] for family, text in targeted_switch_labels.variants(args[0], args[1], tuple(jump_tables))]
            value = prefix + value
    _INSIDE.active = True
    try:
        if current == 'parity':
            python = run(request)
            if full:
                routed_value = value
            else:
                augmented = json.dumps([args, {**kwargs, kw_key: value}], ensure_ascii=False).encode()
                routed_value = run(augmented).get('value')
            diff = int(python.get('value') != routed_value)
            _count(parity_requests=1, parity_calls=1, parity_differences=diff, diff_gated_requests=1)
            if diff:
                log.warning('Rust diff_gated_repairs (%s) differs from the Python worker', rust_call['name'])
            return python
        _count(diff_gated_requests=1, python_calls=0 if full else 1)
        if full:
            return _result(value)
        augmented = json.dumps([args, {**kwargs, kw_key: value}], ensure_ascii=False).encode()
        return run(augmented)
    finally:
        _INSIDE.active = False


def plan_draft(request):
    """(args, kwargs, {call_idx: rust_call}, {call_idx: (src_hash, src, kind, name)}) for a `draft_repairs.variants` request,
    or None when nothing in it can be offloaded to Rust."""
    if isinstance(request, (bytes, bytearray)):
        if request.startswith(b'P') or b'"_call"' in request or b'"_rust_draft"' in request:
            return None
    elif isinstance(request, str):
        if request.startswith('P') or '"_call"' in request or '"_rust_draft"' in request:
            return None
    else:
        return None
    try:
        args, kwargs = json.loads(request)
    except (ValueError, TypeError):
        return None
    if (not isinstance(args, list) or len(args) < 3 or not isinstance(kwargs, dict)
            or '_call' in kwargs or '_rust_draft' in kwargs):
        return None
    source, name, arch = args[0], args[1], args[2]
    if not (isinstance(source, str) and isinstance(name, str) and isinstance(arch, str)):
        return None
    asm = args[3] if len(args) > 3 else kwargs.get('asm', '')
    flags = tuple(args[4]) if len(args) > 4 else tuple(kwargs.get('flags', ()))
    if not isinstance(asm, str):
        return None
    generation = kwargs.get('_generation')
    if isinstance(generation, dict) and generation.get('deadline') is not None and time.monotonic() >= generation['deadline']:
        return None
    gen_families = set(generation['families']) if isinstance(generation, dict) and 'families' in generation else None
    partition = kwargs.get('_partition')
    skip_stages = frozenset(kwargs.get('_skip_stages') or ())
    try:
        from decomprepair import m2c_spelling

        from ..forks.csource import _blank, find
        from . import draft_repairs, library_registry, rust_twins

        limit = kwargs.get('limit', draft_repairs.LIMIT)
        header = kwargs.get('header', '')
        tables = kwargs.get('tables', ())
        callees = kwargs.get('callees', '')
        entry_scope = kwargs.get('entry_scope', None)
        words = kwargs.get('words', None)
        spellings = [source]
        try:
            written = m2c_spelling.plain(source)
        except Exception:  # noqa: BLE001
            written = source
        if written != source:
            spellings.append(written)
        routed = {}
        meta = {}
        next_index = 0
        declared_all = _declared_all()
        twins_enabled = os.environ.get('DECOMP_RUST_TWINS') != '0' and rust_twins._core() is not None
        twin_table = rust_twins._table() if twins_enabled else {}
        for src in spellings:
            span = find(src, name)
            if span is None:
                continue
            start, end = span
            clean = _blank(src)
            opening = clean.find('{', start, end)
            if opening < 0:
                continue
            has_directives = '#' in clean[opening:end]
            has_switch_cases = arch == 'mips' and len(re.findall(r'\bcase\b', clean[start:end])) >= 3
            src_hash = hashlib.sha256(src.encode()).hexdigest()
            context = library_registry.draft_context(src, name, header, arch, asm, flags, words, callees, tables)
            for repair in library_registry.runnable('draft', arch, unlimited=limit is None, directives=has_directives):
                if getattr(repair, 'rule', False):
                    continue
                if gen_families is not None and repair.families and not gen_families.intersection(repair.families):
                    continue
                function = repair.function()
                stage = function.__module__ + '.' + function.__qualname__
                if not _partition_keeps(partition, stage) or stage in skip_stages:
                    continue
                if not declared_all and not (getattr(function, 'rust_twin', None) or getattr(repair, 'rust_only', False)):
                    continue
                arguments = repair.arguments(context)
                try:
                    ctx_json = {key: value if key == 'words' else _jsonable(value) for key, value in arguments.items()}
                except ValueError:
                    continue
                routed[next_index] = {'kind': 'run', 'module': repair.module, 'context': ctx_json}
                meta[next_index] = (src_hash, src, 'declared', repair.module)
                next_index += 1
            if twins_enabled:
                twin_ctx = draft_repairs.draft_twin_context(src, name, header, arch, asm, flags, callees, entry_scope)
                for twin_name, signature in list(rust_twins._signatures.items()):
                    if not twin_table.get(twin_name, {}).get('route'):
                        continue
                    if twin_name in draft_repairs.DRAFT_UNCALLED_TWINS:
                        continue
                    if twin_name == 'phantom_local_repairs' and not has_switch_cases:
                        continue
                    stage = f'{rust_twins.PREFIX}{twin_name}.variants'
                    if not _partition_keeps(partition, stage) or stage in skip_stages:
                        continue
                    if gen_families is not None:
                        mod_families = getattr(sys.modules.get(f'{rust_twins.PREFIX}{twin_name}'), 'FAMILIES', ())
                        if mod_families and not gen_families.intersection(mod_families):
                            continue
                    bound_args = rust_twins.bind_context(signature, twin_ctx, draft_repairs.DRAFT_TWIN_OVERRIDES.get(twin_name))
                    if bound_args is None:
                        continue
                    try:
                        wire = _jsonable(bound_args)
                    except ValueError:
                        continue
                    routed[next_index] = {'kind': 'dispatch', 'name': f'{twin_name}.variants', 'args': wire}
                    meta[next_index] = (src_hash, src, 'twin', twin_name)
                    next_index += 1
    except Exception as error:  # noqa: BLE001 (routing is optional: the worker answers as before)
        log.info('Rust draft routing skipped a request: %s', error)
        return None
    return (args, kwargs, routed, meta) if routed else None


def _encode_twin_hit(base, items):
    from . import proposal_wire
    out = []
    for item in items:
        if isinstance(item, list) and len(item) == 2 and isinstance(item[0], str) and isinstance(item[1], str):
            out.append([item[0], proposal_wire.splice(base, item[1])])
        elif isinstance(item, str):
            out.append(proposal_wire.splice(base, item))
        else:
            out.append(item)
    return out


def _pack_draft_answers(answered, meta, source=None, plain=None):
    from . import proposal_wire
    by_source = {}
    for index, value in answered.items():
        src_hash, src, kind, name = meta[index]
        entry = by_source.setdefault(src_hash, {'twins_empty': [], 'twins_hits': {}, 'declared_empty': [], 'declared_hits': {}})
        if kind == 'twin':
            if not value:
                entry['twins_empty'].append(name)
            else:
                entry['twins_hits'][name] = _encode_twin_hit(src, value)
        else:
            if not value:
                entry['declared_empty'].append(name)
            else:
                entry['declared_hits'][name] = [[family, proposal_wire.splice(src, text)] for family, text in value]
    if source is not None:
        by_source['plain'] = None if (plain is None or plain == source) else proposal_wire.splice(source, plain)
    return by_source


def _route_draft(request, run, check, current):
    planned = plan_draft(request)
    if planned is None:
        return None
    args, kwargs, routed, meta = planned
    answered = _ask(routed, check)
    if not answered:
        return None
    raw_source = args[0]
    plain = next((src for _h, src, _k, _n in meta.values() if src != raw_source), None)
    by_source = _pack_draft_answers(answered, meta, source=raw_source, plain=plain)
    augmented = json.dumps([args, {**kwargs, '_rust_draft': by_source}], ensure_ascii=False).encode()
    _INSIDE.active = True
    try:
        if current == 'parity':
            python = run(request)
            routed_result = run(augmented)
            diff = int(python.get('candidates') != routed_result.get('candidates'))
            _count(parity_requests=1, parity_calls=len(answered), parity_differences=diff, draft_requests=1)
            if diff:
                log.warning('Rust draft pass for %s differs from the Python worker (%d vs %d candidates)',
                            args[1], len(routed_result.get('candidates') or ()), len(python.get('candidates') or ()))
            return python
        _count(draft_requests=1)
        return run(augmented)
    finally:
        _INSIDE.active = False


def draft_proposals(args, kwargs, check):
    """Answer a `draft_repairs.variants` request directly from `rust-deep-lanes` (declared repairs + Rust twins, both
    raw and `m2c_spelling.plain` spellings) without spawning a `py-deep-proposals` Python worker.

    Used by `profile_climb` during `prepass_only=True` so alternate-profile climbs do not spin up a pool of Python
    proposal workers in `py-deep-lanes`. Returns `(choices, labels)` or `None` when disabled (`DECOMP_RUST_GENERATE=off`
    / `parity`, or `DECOMP_RUST_PROFILE_CLIMB_PROPOSALS=off`) or when `rust-deep-lanes` cannot answer."""
    if mode() != 'on' or getattr(_INSIDE, 'active', False):
        return None
    if os.environ.get('DECOMP_RUST_PROFILE_CLIMB_PROPOSALS', '').strip().lower() in DISABLED:
        return None
    try:
        request = json.dumps([list(args), dict(kwargs)], ensure_ascii=False).encode()
    except (TypeError, ValueError):
        return None
    planned = plan_draft(request)
    if planned is None:
        return None
    parsed_args, parsed_kwargs, routed, meta = planned
    answered = _ask(routed, check)
    if not answered:
        return None
    raw_source = parsed_args[0]
    seen = {raw_source}
    for _src_hash, src, _kind, _name in meta.values():
        if src != raw_source:
            seen.add(src)
    choices, labels = [], {}
    for index in sorted(answered):
        _src_hash, _src, kind, name = meta[index]
        items = answered[index]
        if not isinstance(items, list):
            continue
        for item in items:
            if kind == 'declared':
                if not (isinstance(item, list) and len(item) == 2 and isinstance(item[0], str) and isinstance(item[1], str)):
                    continue
                family, text = item[0], item[1]
            elif isinstance(item, list) and len(item) == 2 and isinstance(item[0], str) and isinstance(item[1], str):
                family, text = item[0], item[1]
            elif isinstance(item, str):
                family, text = name, item
            else:
                continue
            if text in seen:
                continue
            seen.add(text)
            choices.append(text)
            labels[text] = family
    from . import draft_repairs
    limit = parsed_kwargs.get('limit', draft_repairs.LIMIT)
    if limit is not None:
        choices = choices[:limit]
        labels = {text: labels[text] for text in choices}
    _count(draft_requests=1, python_calls=0)
    return choices, labels


def route(request, run, check):
    """The worker's answer to `request` with its Rust calls answered by the lane process, or None (the caller asks the worker as
    always). `run(request)` asks the Python worker (for what is left over, or the whole request in parity mode)."""
    current = mode()
    if not current or getattr(_INSIDE, 'active', False):
        return None
    planned = plan(request)
    if planned is None:
        if (diff_gated := _route_diff_gated(request, run, check, current)) is not None:
            return diff_gated
        return _route_draft(request, run, check, current)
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
