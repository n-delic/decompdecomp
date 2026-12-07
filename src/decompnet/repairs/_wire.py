"""The Rust library's wire format, as the Python `decomprepair._rust_core` spoke it, and the JSON its `_json` entry points answer.

Arguments go in the raw `u:` form (`decomprepair_dispatch_json` sets raw mode per call): text escapes `\\`, tab, newline and
the separators `,[](){}=` so a text inside a list never splits it; ints in decimal, bools `1`/`0`, None `none`, sequences
`[a,b]`, bytes as a list of ints, a dict as a list of `[key,value]` pairs, a set sorted. Anything else (a float, a function,
an object) has no encoding: `Unencodable`, which the caller turns into a sentence.

Answers come back as JSON: a tuple is `{"t": [...]}` (the only object the converter writes), so `answer` makes it a tuple
again; lists stay lists. The frozen values in tables.json use their own tags (`untag`)."""
from __future__ import annotations

import json
import re
import threading

_RAW = str.maketrans({'\\': '\\\\', '\t': '\\T', '\n': '\\N', ',': '\\C', '[': '\\L', ']': '\\R', '(': '\\P', ')': '\\Q',
                      '=': '\\E', '{': '\\B', '}': '\\D'})


class Unencodable(TypeError):
    """An argument the wire format has no encoding for."""


_TEXTS: dict = {}   # text -> encoded: a pass sends the same source thousands of times (often as a new object, so by value)
_TEXTS_LOCK = threading.Lock()
_TEXTS_SIZE = 64
_SHORT = 256        # shorter texts are encoded each time (cheaper than the lookup)


def _text(value: str) -> str:
    if len(value) < _SHORT:
        return 'u:' + value.translate(_RAW)
    found = _TEXTS.get(value)
    if found is not None:
        return found
    encoded = 'u:' + value.translate(_RAW)
    with _TEXTS_LOCK:
        if len(_TEXTS) >= _TEXTS_SIZE:
            _TEXTS.pop(next(iter(_TEXTS)), None)
        _TEXTS[value] = encoded
    return encoded


def encode(value) -> str:
    if value is None:
        return 'none'
    if isinstance(value, bool):
        return '1' if value else '0'
    if isinstance(value, int):
        return str(value)
    if isinstance(value, str):
        return _text(value)
    if isinstance(value, (bytes, bytearray)):
        return '[' + ','.join(str(x) for x in value) + ']'
    if isinstance(value, (list, tuple)):
        return '[' + ','.join(encode(x) for x in value) + ']'
    if isinstance(value, dict):
        return '[' + ','.join('[' + encode(k) + ',' + encode(v) + ']' for k, v in value.items()) + ']'
    if isinstance(value, (set, frozenset)):
        return encode(sorted(value))
    raise Unencodable(f'a {type(value).__name__} argument can not be sent to the Rust library')


def encode_args(values) -> bytes:
    return '\t'.join(encode(value) for value in values).encode('utf-8')


def _tuple_hook(obj):
    if len(obj) == 1 and 't' in obj:
        return tuple(obj['t'])
    return obj


def answer(raw: bytes):
    """A `_json` entry point's answer as Python values (tuples restored)."""
    return json.loads(raw.decode('utf-8'), object_hook=_tuple_hook)


def untag(value):
    """A value frozen by tools/freeze_repair_tables.py back to its Python form."""
    if isinstance(value, dict):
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
    if isinstance(value, list):
        return [untag(v) for v in value]
    return value


_UNRAW = re.compile(r'\\(.)')
_UNRAW_MAP = {'\\': '\\', 'T': '\t', 'N': '\n', 'C': ',', 'L': '[', 'R': ']', 'P': '(', 'Q': ')', 'E': '=', 'B': '{', 'D': '}'}


def unescape(text: str) -> str:
    """Raw `u:` text back to plain (an unknown escape stays as written, as the library leaves it)."""
    if '\\' not in text:
        return text
    return _UNRAW.sub(lambda m: _UNRAW_MAP.get(m.group(1), '\\' + m.group(1)), text)
