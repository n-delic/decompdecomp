"""What a Python function's answer looked like, so the Rust answer is given back in the same shape.

The wire format has lists, tuples, text, ints, bools and None. A Python answer with a dict, a set or a record comes back from
the Rust library flattened: a dict as a list of `[key, value]` pairs, a dict of fixed fields (a record such as
`{'offset': 16, 'callee': 'step'}`) often as a tuple of its values in field order, a set as a list. tools/freeze_repair_tables.py
reads the Python's real answers (recorded by tools/repair_differential.py, synthetic corpus only) and writes each function's
shape into tables.json; `convert` rebuilds the Python value from the Rust one with it. A value that does not fit its shape is
given back unchanged (the differential test then shows it).

Shapes (JSON): `"s"` a scalar, `"n"` None, `["opt", S]`, `["list", S]`, `["tuple", [S...]]`, `["set", S]`, `["frozenset", S]`,
`["dict", K, V, [keys in first-seen order] or null, {key: S} or null]` (the keys and per-key shapes of a record: string keys), `"?"` unknown (left as it is)."""
from __future__ import annotations

SCALAR, NONE, ANY = 's', 'n', '?'


def infer(value, depth=0):
    if depth > 20:
        return ANY
    if value is None:
        return NONE
    if isinstance(value, (bool, int, float, str, bytes)):
        return SCALAR
    if isinstance(value, list):
        return ['list', _items(value, depth)]
    if isinstance(value, tuple):
        return ['tuple', [infer(v, depth + 1) for v in value]]
    if isinstance(value, frozenset):
        return ['frozenset', _items(value, depth)]
    if isinstance(value, set):
        return ['set', _items(value, depth)]
    if isinstance(value, dict):
        keys = list(value)
        key_shape = _items(keys, depth)
        value_shape = _items(list(value.values()), depth)
        record = all(isinstance(k, str) for k in keys) and len(keys) <= 32
        per = {k: infer(v, depth + 1) for k, v in value.items()} if record else None
        return ['dict', key_shape, value_shape, keys if record else None, per]
    return ANY


def _items(values, depth):
    shape = None
    for value in values:
        shape = infer(value, depth + 1) if shape is None else merge(shape, infer(value, depth + 1))
    return NONE if shape is None else shape


def merge(a, b):
    if a == b:
        return a
    if a == NONE and b != NONE:
        return b if isinstance(b, list) and b[0] == 'opt' else ['opt', b]
    if b == NONE:
        return merge(b, a)
    if isinstance(a, list) and a[0] == 'opt':
        return ['opt', merge(a[1], b[1] if isinstance(b, list) and b[0] == 'opt' else b)]
    if isinstance(b, list) and b[0] == 'opt':
        return merge(b, a)
    if not (isinstance(a, list) and isinstance(b, list)) or a[0] != b[0]:
        return SCALAR if a == SCALAR and b == SCALAR else ANY
    kind = a[0]
    if kind in ('list', 'set', 'frozenset'):
        if a[1] == NONE:
            return b
        if b[1] == NONE:
            return a
        return [kind, merge(a[1], b[1])]
    if kind == 'tuple':
        if len(a[1]) != len(b[1]):
            return ANY
        return ['tuple', [merge(x, y) for x, y in zip(a[1], b[1])]]
    if kind == 'dict':
        keys = None
        if a[3] is not None and b[3] is not None:
            keys = list(a[3]) + [k for k in b[3] if k not in a[3]]
            if a[3] != b[3][:len(a[3])] and b[3] != a[3][:len(b[3])]:
                keys = None  # different fields or orders: only the pairs form can be rebuilt
        key_shape = a[1] if b[1] == NONE else b[1] if a[1] == NONE else merge(a[1], b[1])
        value_shape = a[2] if b[2] == NONE else b[2] if a[2] == NONE else merge(a[2], b[2])
        per = None
        if a[4] is not None and b[4] is not None:
            per = dict(a[4])
            for k, v in b[4].items():
                per[k] = merge(per[k], v) if k in per else v
        return ['dict', key_shape, value_shape, keys, per]
    return ANY


def interesting(shape) -> bool:
    """Whether the shape has anything the wire flattens (a dict, a set): only those are worth keeping in the tables."""
    if not isinstance(shape, list):
        return False
    if shape[0] in ('dict', 'set', 'frozenset'):
        return True
    if shape[0] in ('list', 'opt'):
        return interesting(shape[1])
    if shape[0] == 'tuple':
        return any(interesting(s) for s in shape[1])
    return False


def convert(value, shape):
    if shape in (SCALAR, NONE, ANY) or value is None:
        return value
    kind = shape[0]
    if kind == 'opt':
        return convert(value, shape[1])
    if kind == 'list' and isinstance(value, (list, tuple)):
        return [convert(v, shape[1]) for v in value]
    if kind == 'tuple' and isinstance(value, (list, tuple)) and len(value) == len(shape[1]):
        return tuple(convert(v, s) for v, s in zip(value, shape[1]))
    if kind in ('set', 'frozenset') and isinstance(value, (list, tuple)):
        made = [convert(v, shape[1]) for v in value]
        try:
            return set(made) if kind == 'set' else frozenset(made)
        except TypeError:
            return value
    if kind == 'dict':
        keys, per = shape[3], shape[4] or {}
        if isinstance(value, tuple) and keys is not None and len(value) == len(keys):
            return {k: convert(v, per.get(k, shape[2])) for k, v in zip(keys, value)}
        if isinstance(value, (list, tuple)) and all(isinstance(p, (list, tuple)) and len(p) == 2 for p in value):
            try:
                return {_hashable(convert(k, shape[1])): convert(v, per.get(k, shape[2]) if isinstance(k, str) else shape[2])
                        for k, v in value}
            except TypeError:
                return value
    return value


def _hashable(value):
    return tuple(_hashable(v) for v in value) if isinstance(value, list) else value
