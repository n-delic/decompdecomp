"""`decomprepair.registry` on the Rust backend: the declared repairs as the library lists them (`decomprepair_registry_json`).

The same names the app uses of the Python registry: `CONTEXT`, `OPTIONAL`, `LANES`, `Repair` (with `runs_in`, `function`,
`arguments`), `declared`/`all`, `get`, `problems`, `pairs`, `run`. A repair's `variants` is `decompnet.repairs.<module>.variants`
when the tables know it (the same function a hand-wired call reaches, so a monkeypatch of one is seen by both), else a function
that asks `decomprepair_run_json` (Rust-only modules and the JSON rules, whose `variants` the Python never had). `run` always asks
`decomprepair_run_json`, which labels the children the way `registry.pairs` did.

The JSON rules (`DECOMP_REPAIR_RULES`, app/repair_rules.py) are read by the library itself, from the same folders."""
from __future__ import annotations

import json
import sys
import types
from dataclasses import dataclass

from . import _library, _rust

CONTEXT = ('source', 'name', 'header', 'arch', 'asm', 'flags', 'words', 'callees', 'tables', 'rows')
OPTIONAL = ('words', 'callees', 'tables', 'rows')  # as the library's registry.rs lists them
LANES = ('draft', 'beam', 'local')
DEFAULT_ORDER = 1000


@dataclass(frozen=True)
class Repair:
    module: str
    families: tuple
    variants: object
    needs: tuple
    order: int
    lanes: tuple
    archs: tuple
    directives: bool = False
    rule: bool = False
    sdk: bool = False
    rust_only: bool = False

    def runs_in(self, lane, arch=None):
        return lane in self.lanes and (not self.archs or arch is None or arch in self.archs)

    def function(self):
        """`variants` as its module has it now (a monkeypatched function is honoured, as the Python registry did)."""
        found = sys.modules.get(f'{_rust.PACKAGE}.{self.module}')
        return getattr(found, 'variants', self.variants) if found is not None and not self.rule else self.variants

    def arguments(self, context):
        return {key: context[key] for key in self.needs if key in context or key not in OPTIONAL}


def _json_ready(value):
    if isinstance(value, tuple):
        return [_json_ready(v) for v in value]
    if isinstance(value, list):
        return [_json_ready(v) for v in value]
    if isinstance(value, dict):
        return {k: _json_ready(v) for k, v in value.items()}
    return value


class RunError(RuntimeError):
    def __init__(self, module, kind, message):
        super().__init__(f'{module}: {message} ({kind})')
        self.kind = kind


def run_json(module, context):
    """[(family, source)] from `decomprepair_run_json`; RunError (with the library's `kind`) when it did not answer."""
    library = _library.load()
    body = json.dumps({'module': module, 'context': _json_ready(context)}, ensure_ascii=False).encode('utf-8')
    raw = library.request('decomprepair_run_json', body)
    if raw is None:
        raise RunError(module, 'request', 'the library rejected the request')
    answer = json.loads(raw.decode('utf-8'))
    if 'error' in answer:
        _rust.STATS[('declined', f'registry.run:{module}')] += 1
        raise RunError(module, answer.get('kind', ''), answer['error'])
    return [(child['family'], child['source']) for child in answer.get('children', [])]


def _runner(module):
    def variants(**context):
        return run_json(module, context)
    variants.__name__ = variants.__qualname__ = 'variants'
    variants.__module__ = f'{_rust.PACKAGE}.{module}'
    variants.rust_runner = True
    return variants


_DECLARED: list = []


def declared():
    """Every declared repair, lowest `order` first, then by module, as the library lists them now (rules included)."""
    library = _library.load()
    raw = library.registry_text()
    if raw is None:
        raise _library.LibraryMissing(f'this build of the Rust repair library ({library.path}) has no decomprepair_registry_json')
    text = raw.decode('utf-8')
    if _DECLARED and _DECLARED[0] == text:
        return _DECLARED[1]
    known = _rust.tables()['modules']
    items = []
    for entry in json.loads(text):
        module = entry['module']
        if not entry.get('rule') and 'variants' in known.get(module, {}).get('functions', {}) \
                and f'{module}.variants' in _rust.twins():
            variants = _rust.module(module).variants
        else:
            variants = _runner(module)
            if not entry.get('rule') and f'{_rust.PACKAGE}.{module}' not in sys.modules:
                # a Rust-only module: its FAMILIES come from the registry (repair_generation reads them off the module)
                made = types.ModuleType(f'{_rust.PACKAGE}.{module}')
                made.FAMILIES = tuple(entry.get('families', ()))
                made.variants = variants
                sys.modules[made.__name__] = made
        items.append(Repair(module=module, families=tuple(entry.get('families', ())), variants=variants,
                            needs=tuple(entry.get('needs', ('source', 'name'))), order=int(entry.get('order', DEFAULT_ORDER)),
                            lanes=tuple(entry.get('lanes', LANES)), archs=tuple(entry.get('archs', ())),
                            directives=bool(entry.get('directives')), rule=bool(entry.get('rule')), sdk=bool(entry.get('sdk')),
                            rust_only=bool(entry.get('rust_only'))))
    items.sort(key=lambda item: (item.order, item.module))
    _DECLARED[:] = [text, items]
    return items


def get(module):
    for item in declared():
        if item.module == module:
            return item
    return None


def problems(repair):
    """What would stop a caller from running `repair`; the library checks its own declarations (`registry --problems`)."""
    out = []
    if not callable(repair.variants):
        out.append(f'{repair.module}: "variants" is not a function')
    if not repair.families:
        out.append(f'{repair.module}: "families" must list the family names the children are labelled with')
    if [key for key in repair.needs if key not in CONTEXT]:
        out.append(f'{repair.module}: needs {repair.needs} are not context a caller supplies (one of {CONTEXT})')
    bad = [lane for lane in repair.lanes if lane not in LANES] or ([] if repair.lanes else ['(none)'])
    if bad:
        out.append(f'{repair.module}: lanes {bad} are not among {LANES}')
    return out


def pairs(repair, result):
    family = repair.families[0] if repair.families else repair.module
    out = []
    for item in result or ():
        if isinstance(item, str):
            out.append((family, item))
        else:
            label, text = item
            out.append((label, text))
    return out


def run(module, **context):
    """[(family, source)] of the declared repair `module` (the call the proposal subprocess makes by name)."""
    repair = get(module)
    if repair is None:
        raise ValueError(f'{module} is not a declared repair')
    if not (repair.runs_in('draft') or repair.runs_in('beam') or repair.runs_in('local')):
        return []
    found = sys.modules.get(f'{_rust.PACKAGE}.{module}')
    patched = getattr(found, 'variants', None) if found is not None else None
    if patched is not None and not (getattr(patched, 'rust_twin', None) or getattr(patched, 'rust_runner', False)
                                    or getattr(patched, 'rust_missing', False)):
        return pairs(repair, patched(**repair.arguments(context)))  # a test's or a hot patch's replacement
    try:
        return run_json(module, repair.arguments(context))
    except RunError as error:
        if error.kind == 'missing':
            raise TypeError(str(error)) from None
        raise _rust.RepairDeclined(str(error)) from None


def make_module():
    made = types.ModuleType(f'{_rust.PACKAGE}.registry')
    for name in ('CONTEXT', 'OPTIONAL', 'LANES', 'DEFAULT_ORDER', 'Repair', 'declared', 'get', 'problems', 'pairs', 'run'):
        setattr(made, name, globals()[name])
    made.all = declared
    made.declared.cache_clear = lambda: _DECLARED.clear()
    return made
