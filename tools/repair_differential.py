#!/usr/bin/env python3
"""Differential test of the Rust backend of `decompnet.repairs` against the last Python library (v0.6.716).

The oracle is the Python package itself, pure Python (`DECOMP_RUST_CORE=0`, the v0.6.716 source first on `PYTHONPATH`).
Its answers are recorded where the app really calls it, then replayed through the shim on the Rust library:

    # 1. record: every app -> library call the run makes (only the outermost: the library's calls to itself are not the app's),
    #    with its arguments as the app passed them, the Python's answer, and whether the Python changed an argument in place
    REPAIR_RECORD_DIR=OUT PYTHONPATH=<oracle>/src:tools DECOMP_RUST_CORE=0 python -m pytest -p repair_differential tests/...
    REPAIR_RECORD_DIR=OUT PYTHONPATH=<oracle>/src:tools DECOMP_RUST_CORE=0 python tools/repair_differential.py corpus FILE.c...
    # 2. replay: the same calls through `decompnet.repairs` with DECOMP_REPAIR_BACKEND=rust, compared exactly
    DECOMP_REPAIR_BACKEND=rust DECOMP_REPAIR_LIB=<lib> python tools/repair_differential.py replay OUT [--json F] [--md F]

Only calls whose every argument has a wire form are recorded (the others are counted per function: those need an adapter
whatever the library answers). Each replayed call is classified:
  equal            the same value, types included
  containers       equal once lists and tuples are not told apart (the wire format has one sequence type for arguments)
  order            the same items in another order
  set_as_list      the Python answered a set or frozenset, the Rust the same items as a list
  declined         the Rust answered nothing (`RepairDeclined`) where the Python answered (`declined_empty`: Python's was empty)
  python_raised    the Python raised and the Rust answered (`both_failed`: both did not answer)
  no_twin          the shim has no twin for the name (NoRustTwin)
  differ           anything else: a real difference until explained
and `mutates` counts the calls whose arguments the Python changed in place, which a call through the ABI can never do.
No C or game data is written by this tool beyond the recordings in OUT, which hold what the corpus held (synthetic sources)."""
from __future__ import annotations

import argparse
import collections
import dataclasses
import functools
import inspect
import json
import os
import re
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PER_FUNCTION = int(os.environ.get('REPAIR_RECORD_LIMIT') or 200)
MAX_TEXT = 400_000


class Untaggable(TypeError):
    pass


def tag(value, depth=0):
    if depth > 30:
        raise Untaggable('too deep')
    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, float):
        return {'float': repr(value)}
    if isinstance(value, tuple):
        return {'tuple': [tag(v, depth + 1) for v in value]}
    if isinstance(value, list):
        return {'list': [tag(v, depth + 1) for v in value]}
    if isinstance(value, frozenset):
        return {'frozenset': sorted((tag(v, depth + 1) for v in value), key=repr)}
    if isinstance(value, set):
        return {'set': sorted((tag(v, depth + 1) for v in value), key=repr)}
    if isinstance(value, dict):
        return {'dict': [[tag(k, depth + 1), tag(v, depth + 1)] for k, v in value.items()]}
    if isinstance(value, (bytes, bytearray)):
        return {'bytes': bytes(value).hex()}
    if isinstance(value, re.Pattern):
        return {'pattern': value.pattern, 'flags': value.flags}
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {'object': f'{type(value).__module__}.{type(value).__qualname__}',
                'fields': {f.name: tag(getattr(value, f.name), depth + 1) for f in dataclasses.fields(value)}}
    raise Untaggable(type(value).__name__)


def untag(value):
    if isinstance(value, dict):
        if 'float' in value:
            return float(value['float'])
        if 'tuple' in value:
            return tuple(untag(v) for v in value['tuple'])
        if 'list' in value:
            return [untag(v) for v in value['list']]
        if 'set' in value:
            return {untag(v) for v in value['set']}
        if 'frozenset' in value:
            return frozenset(untag(v) for v in value['frozenset'])
        if 'dict' in value:
            return {untag(k): untag(v) for k, v in value['dict']}
        if 'bytes' in value:
            return bytes.fromhex(value['bytes'])
        if 'pattern' in value:
            return re.compile(value['pattern'], value['flags'])
    return value


def _wire_safe(value, depth=0):
    """Whether the wire format can carry `value` (the shim's encoder), checked without importing it."""
    if depth > 30:
        return False
    if value is None or isinstance(value, (bool, int, str, bytes, bytearray)):
        return True
    if isinstance(value, (list, tuple, set, frozenset)):
        return all(_wire_safe(v, depth + 1) for v in value)
    if isinstance(value, dict):
        return all(_wire_safe(k, depth + 1) and _wire_safe(v, depth + 1) for k, v in value.items())
    return False


# ---- recording (python backend, oracle library)

class Recorder:
    def __init__(self, folder: Path):
        folder.mkdir(parents=True, exist_ok=True)
        self.path = folder / f'record-{os.getpid()}-{int(time.time() * 1000)}.jsonl'
        self.handle = open(self.path, 'a', encoding='utf-8')
        self.lock = threading.Lock()
        self.depth = threading.local()
        self.counts = collections.Counter()
        self.seen = set()
        self.skipped = collections.Counter()
        self.called = collections.Counter()

    def wrap(self, module_name, name, function):
        qualified = f'{module_name}.{name}'
        recorder = self
        generator = inspect.isgeneratorfunction(function)

        @functools.wraps(function)
        def wrapper(*args, **kwargs):
            depth = getattr(recorder.depth, 'value', 0)
            if depth:
                return function(*args, **kwargs)
            recorder.called[qualified] += 1
            if recorder.counts[qualified] >= PER_FUNCTION or not (_wire_safe(args) and _wire_safe(kwargs)):
                if not (_wire_safe(args) and _wire_safe(kwargs)):
                    recorder.skipped[qualified] += 1
                recorder.depth.value = 1
                try:
                    return function(*args, **kwargs)
                finally:
                    recorder.depth.value = 0
            try:
                before = json.dumps([tag(list(args)), tag(kwargs)], ensure_ascii=False, sort_keys=True)
            except Untaggable:
                recorder.skipped[qualified] += 1
                return function(*args, **kwargs)
            key = (qualified, before)
            recorder.depth.value = 1
            started = time.perf_counter()
            error = None
            try:
                result = function(*args, **kwargs)
                if generator or inspect.isgenerator(result):
                    result = list(result)
                    produced = iter(result)
                else:
                    produced = result
            except BaseException as raised:  # noqa: BLE001 - recorded, then raised again
                error = raised
            finally:
                recorder.depth.value = 0
            elapsed = time.perf_counter() - started
            if key not in recorder.seen and len(before) < MAX_TEXT:
                recorder.seen.add(key)
                try:
                    after = json.dumps([tag(list(args)), tag(kwargs)], ensure_ascii=False, sort_keys=True)
                    line = {'f': qualified, 'call': json.loads(before), 'mutates': after != before, 'ms': round(elapsed * 1000, 3)}
                    if error is not None:
                        line['exc'] = type(error).__name__
                    else:
                        line['result'] = tag(result)
                    text = json.dumps(line, ensure_ascii=False)
                except (Untaggable, ValueError):
                    text = json.dumps({'f': qualified, 'untaggable_result': True})
                with recorder.lock:
                    recorder.counts[qualified] += 1
                    recorder.handle.write(text + '\n')
            if error is not None:
                raise error
            return produced

        wrapper.__wrapped_for_record__ = function
        return wrapper

    def install(self, tables):
        import importlib
        installed = 0
        for module_name, entry in tables['modules'].items():
            try:
                module = importlib.import_module(f'decomprepair.{module_name}')
            except Exception:  # noqa: BLE001 - a module the oracle can't import has nothing to record
                continue
            for name in entry.get('functions', {}):
                function = getattr(module, name, None)
                if callable(function) and not hasattr(function, '__wrapped_for_record__') and not inspect.isclass(function):
                    setattr(module, name, self.wrap(module_name, name, function))
                    installed += 1
        return installed

    def close(self):
        with self.lock:
            if self.handle.closed:
                return
            summary = {'summary': True, 'called': dict(self.called), 'skipped_unencodable': dict(self.skipped)}
            self.handle.write(json.dumps(summary) + '\n')
            self.handle.close()


_RECORDER = []


def start_recording():
    folder = os.environ.get('REPAIR_RECORD_DIR')
    if not folder or _RECORDER:
        return None
    if os.environ.get('DECOMP_RUST_CORE') != '0':
        raise SystemExit('recording needs DECOMP_RUST_CORE=0: the oracle must answer in pure Python')
    tables = json.loads((ROOT / 'src' / 'decompnet' / 'repairs' / 'tables.json').read_text(encoding='utf-8'))
    recorder = Recorder(Path(folder))
    recorder.install(tables)
    _RECORDER.append(recorder)
    import atexit
    atexit.register(recorder.close)
    return recorder


# pytest plugin hooks (`-p repair_differential` with tools/ on PYTHONPATH)
def pytest_configure(config):
    start_recording()


# ---- the corpus: the draft pass over C files

FUNCTION = re.compile(r'^[A-Za-z_][\w \*]*?\b([A-Za-z_]\w*)\s*\([^;{}]*\)\s*\{', re.M)


def functions_in(text):
    """(name, the function's text) of each top-level function definition, found by brace matching (synthetic sources only)."""
    out = []
    for match in FUNCTION.finditer(text):
        depth, at = 0, match.end() - 1
        while at < len(text):
            if text[at] == '{':
                depth += 1
            elif text[at] == '}':
                depth -= 1
                if depth == 0:
                    out.append((match[1], text[match.start():at + 1] + '\n'))
                    break
            at += 1
    return out


def corpus(files, arch, limit):
    recorder = start_recording()
    from decompnet.app import draft_repairs
    done = 0
    for path in files:
        text = Path(path).read_text(encoding='utf-8', errors='replace')
        header = '\n'.join(line for line in text.splitlines() if line.startswith(('typedef', 'extern', 'struct', '#define')))
        for name, source in functions_in(text):
            if done >= limit:
                break
            started = time.perf_counter()
            try:
                out = draft_repairs.variants(source, name, arch, '', (), None, limit=None, header=header)
            except Exception as error:  # noqa: BLE001 - recorded calls are what matter here
                print(f'{path}:{name}: {type(error).__name__}: {error}')
                continue
            done += 1
            print(f'{Path(path).name}:{name}: {len(out)} proposals in {time.perf_counter() - started:.2f}s', flush=True)
    if recorder:
        recorder.close()
        _RECORDER.clear()


# ---- replay (rust backend)

def _plain(value):
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    if isinstance(value, (set, frozenset)):
        return sorted((_plain(v) for v in value), key=repr)
    if isinstance(value, dict):
        return sorted(([_plain(k), _plain(v)] for k, v in value.items()), key=repr)
    return value


def classify(python, rust):
    if isinstance(python, dict) and 'object' in python or (isinstance(python, list) and python and isinstance(python[0], dict)
                                                          and 'object' in python[0]):
        return 'python_object'
    if type(python) is type(rust) and python == rust and repr(python) == repr(rust):
        return 'equal'
    if _plain(python) == _plain(rust) and not isinstance(python, (set, frozenset, dict)):
        return 'containers'
    if isinstance(python, (set, frozenset)) and isinstance(rust, (list, tuple)) and _plain(python) == sorted(map(_plain, rust), key=repr):
        return 'set_as_list'
    if isinstance(python, dict) and isinstance(rust, (list, tuple)) and _plain(python) == sorted(map(_plain, rust), key=repr):
        return 'dict_as_pairs'
    if isinstance(python, (list, tuple)) and isinstance(rust, (list, tuple)) and len(python) == len(rust) \
            and sorted(map(repr, map(_plain, python))) == sorted(map(repr, map(_plain, rust))):
        return 'order'
    return 'differ'


def replay(folder: Path, json_out: Path | None, md_out: Path | None, only: str | None):
    if os.environ.get('DECOMP_REPAIR_BACKEND') != 'rust':
        raise SystemExit('replay with DECOMP_REPAIR_BACKEND=rust')
    import decompnet.repairs as repairs
    from decompnet.repairs import _rust
    results = collections.defaultdict(collections.Counter)
    samples = collections.defaultdict(list)
    timing = collections.defaultdict(lambda: [0.0, 0.0])
    called, skipped = collections.Counter(), collections.Counter()
    seen = set()
    for path in sorted(folder.glob('record-*.jsonl')):
        for line in path.read_text(encoding='utf-8').splitlines():
            record = json.loads(line)
            if record.get('summary'):
                called.update(record['called'])
                skipped.update(record['skipped_unencodable'])
                continue
            qualified = record['f']
            if only and not re.search(only, qualified) or 'call' not in record:
                continue
            key = (qualified, json.dumps(record['call'], sort_keys=True))
            if key in seen:
                continue
            seen.add(key)
            module_name, name = qualified.split('.', 1)
            args, kwargs = untag(record['call'][0]), untag(record['call'][1])
            if record.get('mutates'):
                results[qualified]['mutates'] += 1
            try:
                function = getattr(getattr(repairs, module_name), name)
            except AttributeError as error:
                results[qualified]['no_twin'] += 1
                samples[(qualified, 'no_twin')].append(str(error)[:200])
                continue
            started = time.perf_counter()
            try:
                answer = function(*args, **kwargs)
                if inspect.isgenerator(answer) or type(answer).__name__ == 'list_iterator':
                    answer = list(answer)
                outcome = None
            except _rust.NoRustTwin as error:
                outcome = 'no_twin'
                answer = str(error)
            except _rust.RepairDeclined as error:
                outcome = 'declined'
                answer = str(error)
            except Exception as error:  # noqa: BLE001 - a shim error is a finding
                outcome = 'shim_error'
                answer = f'{type(error).__name__}: {error}'
            timing[qualified][1] += time.perf_counter() - started
            timing[qualified][0] += record.get('ms', 0) / 1000
            if 'exc' in record:
                kind = 'both_failed' if outcome in ('declined', 'shim_error') else 'python_raised' if outcome is None else outcome
            elif outcome == 'declined':
                expected = untag(record['result'])
                kind = 'declined_empty' if not expected else 'declined'
            elif outcome is not None:
                kind = outcome
            else:
                kind = classify(untag(record['result']), answer)
            results[qualified][kind] += 1
            if kind not in ('equal',) and len(samples[(qualified, kind)]) < 2:
                expected = record.get('result', record.get('exc'))
                samples[(qualified, kind)].append({'python': _short(untag(expected) if 'result' in record else expected),
                                                   'rust': _short(answer), 'call': _short(record['call'])})
    totals = collections.Counter()
    for counts in results.values():
        totals.update(counts)
    data = {'totals': dict(totals), 'functions': {k: dict(v) for k, v in sorted(results.items())},
            'samples': {f'{k[0]} {k[1]}': v for k, v in samples.items()},
            'timing': {k: {'python_s': round(v[0], 4), 'rust_s': round(v[1], 4)} for k, v in timing.items()},
            'called': dict(called), 'skipped_unencodable': dict(skipped), 'stats': repairs.stats()}
    if json_out:
        json_out.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding='utf-8')
    if md_out:
        md_out.write_text(report(data), encoding='utf-8')
    print(json.dumps(data['totals']))
    return data


def _short(value, size=600):
    text = repr(value)
    return text if len(text) <= size else text[:size] + f'... ({len(text)} chars)'


def report(data):
    out = ['# Differential replay: Rust backend vs decomprepair 0.6.716 (Python)', '',
           'Totals (distinct calls): ' + ', '.join(f'{k} {v}' for k, v in sorted(data['totals'].items(), key=lambda x: -x[1])), '',
           f"Functions replayed: {len(data['functions'])}. Functions called with an argument the wire can't carry: "
           f"{len(data['skipped_unencodable'])} ({sum(data['skipped_unencodable'].values())} calls).", '',
           '| function | ' + ' | '.join(KINDS) + ' |', '|---|' + '---|' * len(KINDS)]
    for name, counts in data['functions'].items():
        if set(counts) - {'equal'}:
            out.append(f'| `{name}` | ' + ' | '.join(str(counts.get(k, '')) for k in KINDS) + ' |')
    out += ['', '## Samples', '']
    for key, items in data['samples'].items():
        for item in items:
            out.append(f'- `{key}`: {item}')
    return '\n'.join(out) + '\n'


KINDS = ('equal', 'python_object', 'containers', 'order', 'set_as_list', 'dict_as_pairs', 'declined', 'declined_empty', 'python_raised',
         'both_failed', 'no_twin', 'shim_error', 'differ', 'mutates')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    sub = parser.add_subparsers(dest='command', required=True)
    c = sub.add_parser('corpus', help='record the draft pass over C files')
    c.add_argument('files', nargs='+')
    c.add_argument('--arch', default='mips')
    c.add_argument('--limit', type=int, default=1000)
    r = sub.add_parser('replay', help='replay recordings through the Rust backend')
    r.add_argument('folder', type=Path)
    r.add_argument('--json', type=Path)
    r.add_argument('--md', type=Path)
    r.add_argument('--only')
    args = parser.parse_args(argv)
    if args.command == 'corpus':
        corpus(args.files, args.arch, args.limit)
    else:
        replay(args.folder, args.json, args.md, args.only)
    return 0


if __name__ == '__main__':
    sys.exit(main())
