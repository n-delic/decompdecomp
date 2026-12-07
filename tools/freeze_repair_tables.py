#!/usr/bin/env python3
"""Freeze what the Rust backend of `decompnet.repairs` needs to know about the Python library into one data file.

    PYTHONPATH=<v0.6.716>/src DECOMP_RUST_CORE=0 python -I tools/freeze_repair_tables.py --rust DIR [--out F]

The Rust library answers calls by name in its wire format; it can't say what a Python caller is owed beyond that: the
parameters of each function (so a call with keywords and defaults is laid out in the order the arm reads), whether the
function was a generator, and the module constants the app reads (`FAMILIES`, `FAMILY`, patterns, tables). Those are
facts of the last Python release, v0.6.716, which no longer changes, so they are read from it once and written to
`src/decompnet/repairs/tables.json` (no game data: names, defaults and the library's own constants). The same file
records which `module.function` names the crate has an arm for (`--rust`, a decomp-repair checkout), so a call with no
twin fails with a sentence instead of a null from the library.

Only the names the app uses are frozen (tools/repair_usage_inventory.py finds them), plus each used module's
`variants`, `FAMILIES` and `FAMILY`."""
from __future__ import annotations

import argparse
import importlib
import inspect
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tools'))

import repair_usage_inventory  # noqa: E402

sys.path.insert(0, str(ROOT / 'src'))
from decompnet.repairs import _shape  # noqa: E402  (only the shape module, which imports nothing of the app)


def tagged(value, depth=0):
    """`value` as JSON that `decompnet.repairs._wire.untag` turns back into the same Python value; None when it can't be."""
    if depth > 12:
        return None
    if value is None or isinstance(value, (bool, int, float, str)):
        return value if not isinstance(value, float) or value == value else None
    if isinstance(value, tuple):
        items = [tagged(v, depth + 1) for v in value]
        return None if any(i is None and v is not None for i, v in zip(items, value)) else {'tuple': items}
    if isinstance(value, list):
        items = [tagged(v, depth + 1) for v in value]
        return None if any(i is None and v is not None for i, v in zip(items, value)) else {'list': items}
    if isinstance(value, (set, frozenset)):
        try:
            ordered = sorted(value, key=repr)
        except TypeError:
            return None
        items = [tagged(v, depth + 1) for v in ordered]
        if any(i is None and v is not None for i, v in zip(items, ordered)):
            return None
        return {'frozenset' if isinstance(value, frozenset) else 'set': items}
    if isinstance(value, dict):
        pairs = [[tagged(k, depth + 1), tagged(v, depth + 1)] for k, v in value.items()]
        if any((pk is None and k is not None) or (pv is None and v is not None) for (pk, pv), (k, v) in zip(pairs, value.items())):
            return None
        return {'dict': pairs}
    if isinstance(value, bytes):
        return {'bytes': value.hex()}
    if isinstance(value, re.Pattern):
        if isinstance(value.pattern, bytes):
            return None
        return {'pattern': value.pattern, 'flags': value.flags & ~re.UNICODE}
    return None


def describe_function(function):
    try:
        signature = inspect.signature(function)
    except (TypeError, ValueError):
        return None
    params = []
    for parameter in signature.parameters.values():
        kind = {parameter.POSITIONAL_ONLY: 'pos', parameter.POSITIONAL_OR_KEYWORD: 'pos', parameter.KEYWORD_ONLY: 'kw',
                parameter.VAR_POSITIONAL: 'varargs', parameter.VAR_KEYWORD: 'varkw'}[parameter.kind]
        entry = {'name': parameter.name, 'kind': kind}
        if parameter.default is not parameter.empty:
            default = tagged(parameter.default)
            if default is None and parameter.default is not None:
                entry['default_unsupported'] = type(parameter.default).__name__
            else:
                entry['default'] = default
        params.append(entry)
    return {'params': params, 'generator': inspect.isgeneratorfunction(function)}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--rust', type=Path, required=True, help='a decomp-repair (Rust) checkout, for its dispatch arms')
    parser.add_argument('--out', type=Path, default=ROOT / 'src' / 'decompnet' / 'repairs' / 'tables.json')
    parser.add_argument('--records', type=Path, action='append', default=[],
                        help='recordings of the Python answers (tools/repair_differential.py): each function\'s answer shape')
    args = parser.parse_args(argv)
    if os.environ.get('DECOMP_RUST_CORE') != '0':
        parser.error('run with DECOMP_RUST_CORE=0, so every answer read is the Python one')
    import decomprepair
    oracle = Path(decomprepair.__file__).parent
    version = getattr(decomprepair, '__version__', '') or _version(oracle)
    data = repair_usage_inventory.inventory(oracle, args.rust)
    files, arms, _registry, reshaped = repair_usage_inventory.rust_twins(args.rust)
    wanted = {}
    for f in data['functions']:
        wanted.setdefault(f['module'], set()).add(f['name'])
    for module in list(wanted):
        wanted[module] |= {'variants', 'FAMILIES', 'FAMILY'}
    star = {}
    for module in data['star_imported']:  # `from decomprepair.m import *`: every public name, and the list of them
        loaded = importlib.import_module(f'decomprepair.{module}')
        names = list(getattr(loaded, '__all__', None) or [n for n in vars(loaded) if not n.startswith('_')])
        names = [n for n in names if not inspect.ismodule(getattr(loaded, n, None))
                 and getattr(getattr(loaded, n, None), '__module__', f'decomprepair.{module}') == f'decomprepair.{module}'
                 or not callable(getattr(loaded, n, None))]
        star[module] = sorted(n for n in names if not inspect.ismodule(getattr(loaded, n, None)))
        wanted.setdefault(module, set()).update(star[module])
    modules = {}
    problems = []
    for module in sorted(wanted):
        if not (oracle / f'{module}.py').is_file() or module.startswith(('_', 'permuter')) or module in ('native_build',):
            continue
        try:
            loaded = importlib.import_module(f'decomprepair.{module}')
        except Exception as error:  # noqa: BLE001 - a module the oracle can't import is reported, not frozen
            problems.append(f'{module}: {type(error).__name__}: {error}')
            continue
        functions, constants, other = {}, {}, {}
        for name in sorted(wanted[module]):
            if not hasattr(loaded, name):
                continue
            value = getattr(loaded, name)
            if inspect.isclass(value):
                other[name] = 'class'
            elif callable(value) and not isinstance(value, re.Pattern):
                described = describe_function(value)
                if described is None:
                    other[name] = 'callable without a signature'
                else:
                    if getattr(value, '__module__', None) != f'decomprepair.{module}':
                        described['defined_in'] = getattr(value, '__module__', '')
                    functions[name] = described
            elif inspect.ismodule(value):
                other[name] = 'module'
            else:
                frozen = tagged(value)
                if frozen is None and value is not None:
                    other[name] = f'constant of type {type(value).__name__}'
                else:
                    constants[name] = frozen
        modules[module] = {'functions': functions, 'constants': constants, 'unsupported': other}
        if module in star:
            modules[module]['all'] = [n for n in star[module] if n in functions or n in constants]
    shapes, mutating = read_shapes(args.records)
    for qualified, shape in shapes.items():
        module, name = qualified.split('.', 1)
        if module in modules and name in modules[module]['functions'] and _shape.interesting(shape):
            modules[module]['functions'][name]['shape'] = shape
    for qualified in mutating:
        module, name = qualified.split('.', 1)
        if module in modules and name in modules[module]['functions']:
            modules[module]['functions'][name]['mutates'] = True
    for module, entry in modules.items():
        for name, described in entry['functions'].items():
            positional = [p for p in described['params'] if p['kind'] in ('pos', 'kw')]
            arity = repair_usage_inventory.ARITY.get(f'{module}.{name}', 0)
            if arity > len(positional):
                described['reshaped'] = f'its arm reads {arity} arguments where the Python takes {len(positional)}'
            # (decomprepair._rust_core.SKIP_VARIANTS, the 0.6.716 list of variants "with another signature", is stale: on the
            # recorded corpus most of them answer exactly as the Python did, so the arms' own widths decide.)
    rev = _git_head(args.rust)
    out = {'note': 'Generated by tools/freeze_repair_tables.py from decomprepair ' + version + ' (Python) and decomp-repair '
                   + rev + ' (Rust): no game data.',
           'python_version': version, 'rust_ref': rev,
           'twins': sorted(arm for arm in arms if arm.split('.')[0] in modules),
           'reshaped': sorted(m for m in reshaped if m in modules),
           'rust_files': sorted(m for m in files if m in modules),
           'modules': modules}
    text = '{\n' + ',\n'.join(f' {json.dumps(k)}: {json.dumps(v, sort_keys=True, ensure_ascii=False)}' for k, v in out.items() if k != 'modules')
    text += ',\n "modules": {\n' + ',\n'.join(f'  {json.dumps(k)}: {json.dumps(v, sort_keys=True, ensure_ascii=False)}'
                                             for k, v in modules.items()) + '\n }\n}\n'
    args.out.write_text(text, encoding='utf-8')
    print(f'{len(modules)} modules, {sum(len(m["functions"]) for m in modules.values())} functions, '
          f'{sum(len(m["constants"]) for m in modules.values())} constants frozen; '
          f'{sum(len(m["unsupported"]) for m in modules.values())} names not freezable; {len(problems)} import problems')
    for line in problems:
        print('  ' + line)
    return 0


def read_shapes(folders):
    """({module.function: shape of its Python answers}, {module.function that changed an argument in place})."""
    import repair_differential
    shapes, mutating = {}, set()
    for folder in folders:
        for path in sorted(folder.glob('record-*.jsonl')):
            for line in path.read_text(encoding='utf-8').splitlines():
                record = json.loads(line)
                if record.get('summary') or 'result' not in record:
                    continue
                if record.get('mutates'):
                    mutating.add(record['f'])
                value = repair_differential.untag(record['result'])
                if 'object' in json.dumps(record['result'])[:20]:
                    continue
                shape = _shape.infer(value)
                shapes[record['f']] = _shape.merge(shapes[record['f']], shape) if record['f'] in shapes else shape
    return shapes, mutating


def _version(folder):
    for line in (folder.parent.parent / 'pyproject.toml').read_text(encoding='utf-8').splitlines() if (folder.parent.parent / 'pyproject.toml').is_file() else ():
        if line.startswith('version'):
            return line.split('=', 1)[1].strip().strip('"')
    return 'unknown'


def _git_head(folder):
    head = folder / '.git' / 'HEAD'
    try:
        ref = head.read_text().strip()
        if ref.startswith('ref: '):
            return (folder / '.git' / ref[5:]).read_text().strip()[:12]
        return ref[:12]
    except OSError:
        return 'unknown'


if __name__ == '__main__':
    sys.exit(main())
