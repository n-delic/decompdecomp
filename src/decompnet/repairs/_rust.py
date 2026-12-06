"""The Rust backend: each library module as a module object whose functions call the library's `module.function` arm.

`RustModule(name)` is what `from decompnet.repairs import name` gives under DECOMP_REPAIR_BACKEND=rust. Its attributes:
- a function the Python had and the crate has an arm for: a real Python function (so `__module__`, `__qualname__`,
  `inspect.signature` and monkeypatching behave as they did) that lays its arguments out in the Python signature's order,
  defaults and keyword-only ones included (the order every arm reads, docs/INTERFACE.md), calls
  `decomprepair_dispatch_json` and gives back the answer with tuples restored; a function that was a generator returns an
  iterator over the answer;
- a function the crate has no arm for, or one its arm reads in another shape (`reshaped`: a function object or callback the
  ABI can't carry was replaced by names or tables): a function that raises `NoRustTwin` when called, so importing a module
  never fails but using the missing piece does, loudly, never by loading the Python module that is going away;
- a constant (`FAMILIES`, `FAMILY`, patterns, tables): its value frozen from the last Python release (tables.json).

A call the arm declines (the library's `ni`, a panic, an answer outside the wire format: a null from the ABI) raises
`RepairDeclined`. The Python answered those calls, so each is a divergence; the shim counts them (`stats`)."""
from __future__ import annotations

import functools
import inspect
import json
import logging
import os
import sys
import threading
import types
from collections import Counter
from pathlib import Path

from . import _library, _shape, _wire

log = logging.getLogger(__name__)
PACKAGE = __name__.rsplit('.', 1)[0]   # decompnet.repairs
TABLES = Path(__file__).with_name('tables.json')
_LOCK = threading.Lock()
OWNED = frozenset({'symbols'})   # served by the app's own Python copy (owned/): classes and data the ABI can't carry
STATS = Counter()   # (kind, module.function) -> count: declined, no_twin, unencodable
_WARNED = set()


class NoRustTwin(NotImplementedError):
    """The Rust library has no twin for this `module.function` (or reads it in another shape)."""


class RepairDeclined(RuntimeError):
    """The Rust library answered nothing for these arguments (its `ni`, a panic, or an answer outside the wire format)."""


@functools.lru_cache(maxsize=1)
def tables() -> dict:
    return json.loads(TABLES.read_text(encoding='utf-8'))


@functools.lru_cache(maxsize=1)
def twins() -> frozenset:
    return frozenset(tables()['twins'])


def _warn_once(key, message):
    if key not in _WARNED:
        _WARNED.add(key)
        log.warning('%s', message)


def _signature(params) -> inspect.Signature:
    kinds = {'pos': inspect.Parameter.POSITIONAL_OR_KEYWORD, 'kw': inspect.Parameter.KEYWORD_ONLY,
             'varargs': inspect.Parameter.VAR_POSITIONAL, 'varkw': inspect.Parameter.VAR_KEYWORD}
    out = []
    for p in params:
        default = _wire.untag(p['default']) if 'default' in p else inspect.Parameter.empty
        if 'default_unsupported' in p:
            default = _Unsupported(p['default_unsupported'])
        out.append(inspect.Parameter(p['name'], kinds[p['kind']], default=default))
    return inspect.Signature(out)


class _Unsupported:
    """A default the tables could not freeze (an object): a call that leaves it out can't be sent."""

    def __init__(self, kind):
        self.kind = kind

    def __repr__(self):
        return f'<{self.kind} default>'


def call(qualified: str, *args):
    """The arm `qualified` (`module.function`) for positional `args` in its own order; RepairDeclined when it answers nothing."""
    library = _library.load()
    try:
        payload = _wire.encode_args(args)
    except _wire.Unencodable as error:
        STATS[('unencodable', qualified)] += 1
        raise RepairDeclined(f'{qualified}: {error}') from None
    raw = library.call(library.dispatch_json, qualified.encode('utf-8'), payload)
    if raw is None:
        STATS[('declined', qualified)] += 1
        raise RepairDeclined(f'the Rust repair library gave no answer for {qualified} (it declined these arguments or panicked)')
    STATS[('answered', qualified)] += 1
    return _wire.answer(raw)


CACHE = os.environ.get('DECOMP_REPAIR_CACHE', '1').lower() not in ('0', 'off', 'false', 'no')


def _immutable(value, depth=0):
    if value is None or isinstance(value, (bool, int, float, str, bytes)):
        return True
    if isinstance(value, (tuple, frozenset)) and depth < 4:
        return all(_immutable(v, depth + 1) for v in value)
    return False


class _Memo:
    """The answers of one function for its last arguments. Every arm is a pure function of its arguments, and the app asks the
    same question many times (a draft pass called `csource.find` 1,533 times for three functions): the Python library kept such
    answers in `lru_cache`s, and sending a 15 KB source across the ABI costs about 0.6 ms a call. Only immutable answers, or lists
    of them (each caller gets its own list), are kept; arguments that can't be hashed are never cached. DECOMP_REPAIR_CACHE=0
    turns it off."""

    SIZE = 1024

    def __init__(self, compute):
        self.compute = compute
        self.answers = {}
        self.lock = threading.Lock()

    def __call__(self, values):
        key = (values, tuple(type(v) for v in values))  # True and 1 are different arguments to a Rust arm
        try:
            hash(key)
            hashable = True
        except TypeError:
            hashable = False
        if not hashable:  # (outside the except: an error of the call must not carry this one as its context)
            return self.compute(values)
        with self.lock:
            found = self.answers.get(key, _MISSING)
        if found is not _MISSING:
            return list(found) if isinstance(found, list) else found
        result = self.compute(values)
        if self.store(values, result):
            return list(result) if isinstance(result, list) else result
        return result

    def store(self, values, result) -> bool:
        if not (_immutable(result) or (isinstance(result, list) and all(_immutable(v) for v in result))):
            return False
        key = (values, tuple(type(v) for v in values))
        try:
            hash(key)
        except TypeError:
            return False
        with self.lock:
            if len(self.answers) >= self.SIZE:
                self.answers.pop(next(iter(self.answers)), None)
            self.answers[key] = result
        return True


_MISSING = object()
MEMOS = {}   # module.function -> (its _Memo, signature, shape, coercion): what `prefetch` fills


def prefetch(context: dict, threads: int = 4, names=None) -> int:
    """Answer at once, on `threads` of the library's workers (no interpreter lock held), every twin whose parameters `context`
    supplies (source, name, header, arch, asm, flags ...), and keep the answers where the functions look first: a pass that then
    calls them one by one with the same arguments finds them ready. `names`: only these `module.function`s. Returns how many
    were answered. (decomp-repair's `decomprepair_dispatch_many`, 0.6.743 and later; app/rust_twins.py did the same for its twins.)"""
    library = _library.load()
    many = library.json_calls.get('decomprepair_dispatch_many')
    if many is None or not CACHE:
        return 0
    wanted = []
    for module_name, entry in tables()['modules'].items():
        for name, described in entry['functions'].items():
            qualified = f'{module_name}.{name}'
            if (names is not None and qualified not in names) or (names is None and name != 'variants'):
                continue
            if qualified not in twins() or described.get('reshaped') or described.get('mutates') or described.get('generator'):
                continue
            values = []
            for p in described['params']:
                if p['name'] in context:
                    values.append(context[p['name']])
                elif 'default' in p:
                    values.append(_wire.untag(p['default']))
                else:
                    break
            else:
                wanted.append((module_name, name, tuple(values)))
    lines, keys = [], []
    for module_name, name, values in wanted:
        try:
            lines.append(f'{module_name}.{name}\t' + _wire.encode_args(values).decode('utf-8'))
        except _wire.Unencodable:
            continue
        keys.append((module_name, name, values))
    if not lines:
        return 0
    raw = library.request('decomprepair_dispatch_many', '\n'.join(lines).encode('utf-8'), threads)
    answers, at, done = [], 0, 0
    while raw and at < len(raw):
        newline = raw.index(b'\n', at)
        length = int(raw[at:newline])
        answers.append(raw[newline + 1:newline + 1 + length].decode('utf-8'))
        at = newline + 1 + length
    if len(answers) != len(keys):
        return 0
    for (module_name, name, values), text in zip(keys, answers):
        if text == 'ni':
            continue
        function = getattr(module(module_name), name)   # makes the function (and its memo) if it was not yet
        entry = MEMOS.get(f'{module_name}.{name}')
        if entry is None or getattr(function, 'rust_twin', None) is None:
            continue
        memo, _signature_, shape, returns = entry
        try:
            converted = _raw_decode(text)
        except (ValueError, IndexError):
            continue
        if shape is not None:
            converted = _shape.convert(converted, shape)
        if returns is not None and isinstance(converted, list):
            converted = returns(converted)
        memo.store(tuple(values), converted)
        done += 1
    return done


def _raw_decode(raw):
    """The wire format's answer read in Python, as decomprepair._rust_core._dec read it."""
    def split(inner):
        out, depth, start = [], 0, 0
        for i, c in enumerate(inner):
            if c in '[(':
                depth += 1
            elif c in '])':
                depth -= 1
            elif c == ',' and depth == 0:
                out.append(inner[start:i])
                start = i + 1
        out.append(inner[start:])
        return [] if inner == '' else out

    def dec(text, top=True):
        if text == 'none':
            return None
        if text.startswith('u:'):
            return _wire.unescape(text[2:])
        if text.startswith('b:'):
            return text[2:] == '1'
        if text.startswith('i:'):
            return int(text[2:])
        if text.startswith('['):
            return [dec(item, False) for item in split(text[1:-1])]
        if text.startswith('('):
            return tuple(dec(item, False) for item in split(text[1:-1]))
        if text.startswith('s:'):
            return '' if text[2:] == '-' else ''.join(chr(int(h, 16)) for h in text[2:].split('.'))
        return int(text)
    return dec(raw)

_COERCE = {'set': set, 'frozenset': frozenset, 'tuple': tuple, 'dict': dict}


def make_function(module: str, name: str, described: dict):
    qualified = f'{module}.{name}'
    signature = _signature(described['params'])
    generator = described.get('generator', False)
    returns = _COERCE.get(described.get('returns', ''))
    shape = described.get('shape')
    if described.get('mutates'):
        return missing_function(module, name, 'the Python changed an argument in place, which a call through the ABI can not do; '
                                              'it needs an adapter')
    simple = all(p['kind'] == 'pos' and 'default' not in p and 'default_unsupported' not in p for p in described['params'])
    count = len(described['params'])
    if any(p['kind'] in ('varargs', 'varkw') for p in described['params']):
        return missing_function(module, name, 'takes *args or **kwargs, which the wire format has no order for')

    def compute(values):
        result = call(qualified, *values)
        if shape is not None:
            result = _shape.convert(result, shape)
        if returns is not None and isinstance(result, list):
            result = returns(result)
        return result

    remembered = _Memo(compute) if CACHE else None
    if remembered is not None:
        MEMOS[qualified] = (remembered, signature, shape, returns)

    def function(*args, **kwargs):
        if simple and not kwargs and len(args) == count:
            values = args
        else:
            bound = signature.bind(*args, **kwargs)
            bound.apply_defaults()
            values = tuple(bound.arguments[p] for p in signature.parameters)
        for value in values:
            if isinstance(value, _Unsupported):
                raise RepairDeclined(f'{qualified}: its default for a {value.kind} argument has no Rust form; pass it')
        result = remembered(values) if remembered is not None else compute(values)
        return iter(result) if generator and result is not None else result

    function.__name__ = name
    function.__qualname__ = name
    function.__module__ = f'{PACKAGE}.{module}'
    function.__signature__ = signature
    function.__doc__ = f'`decomprepair.{qualified}` on the Rust library.'
    function.rust_twin = qualified
    return function


def missing_function(module: str, name: str, why: str):
    qualified = f'{module}.{name}'

    def function(*_args, **_kwargs):
        STATS[('no_twin', qualified)] += 1
        message = f'decomprepair.{qualified} has no Rust twin ({why}); DECOMP_REPAIR_BACKEND=rust can not run it'
        _warn_once(qualified, message)
        raise NoRustTwin(message)

    function.__name__ = name
    function.__qualname__ = name
    function.__module__ = f'{PACKAGE}.{module}'
    function.rust_twin = None
    function.rust_missing = True
    return function


class RustModule(types.ModuleType):
    """One library module on the Rust backend; attributes are made on first use and kept (so monkeypatch can replace them)."""

    def __init__(self, name: str):
        super().__init__(f'{PACKAGE}.{name}')
        self.__dict__['_library_module'] = name
        self.__dict__['__file__'] = None

    def __getattr__(self, attribute):
        if attribute == '__all__' and 'all' in tables()['modules'].get(self.__dict__['_library_module'], {}):
            return list(tables()['modules'][self.__dict__['_library_module']]['all'])  # `from ... import *` (app/switch_tables.py)
        if attribute.startswith('__'):
            raise AttributeError(attribute)
        module = self.__dict__['_library_module']
        entry = tables()['modules'].get(module, {})
        if attribute in entry.get('constants', {}):
            value = _wire.untag(entry['constants'][attribute])
        elif attribute in entry.get('functions', {}):
            qualified = f'{module}.{attribute}'
            reshaped = entry['functions'][attribute].get('reshaped')
            if reshaped:
                value = missing_function(module, attribute, f'its arm reads another shape of call: {reshaped}')
            elif module in tables()['reshaped'] and qualified not in twins():
                value = missing_function(module, attribute, 'its arm reads another shape of call than the Python function')
            elif qualified in twins():
                value = make_function(module, attribute, entry['functions'][attribute])
            else:
                value = missing_function(module, attribute, 'the crate has no arm for it')
        elif attribute in entry.get('unsupported', {}):
            raise AttributeError(f'decomprepair.{module}.{attribute} is a {entry["unsupported"][attribute]}, which the Rust '
                                 'backend does not provide; stage B must replace this use')
        else:
            raise AttributeError(f'decomprepair.{module} has no {attribute!r} known to the Rust backend (tables.json lists the '
                                 'names the app used of the last Python release)')
        with _LOCK:
            self.__dict__.setdefault(attribute, value)
        return self.__dict__[attribute]

    def __dir__(self):
        entry = tables()['modules'].get(self.__dict__['_library_module'], {})
        return sorted({*self.__dict__, *entry.get('functions', {}), *entry.get('constants', {})})


def module(name: str) -> types.ModuleType:
    """The module object for library module `name` (made once, and registered as `decompnet.repairs.<name>`)."""
    qualified = f'{PACKAGE}.{name}'
    found = sys.modules.get(qualified)
    if found is not None:
        return found
    if name in OWNED:
        import importlib
        made = importlib.import_module(f'{PACKAGE}.owned.{name}')
    elif name == 'registry':
        from . import _registry
        made = _registry.make_module()
    elif name not in tables()['modules']:
        raise ImportError(f'decomprepair.{name} is not a library module the Rust backend knows (tables.json)')
    else:
        made = RustModule(name)
    with _LOCK:
        return sys.modules.setdefault(qualified, made)


def stats() -> dict:
    """{kind: {module.function: count}} of what the Rust backend answered, declined and could not run in this process."""
    out = {}
    for (kind, qualified), count in STATS.items():
        out.setdefault(kind, {})[qualified] = count
    return out
