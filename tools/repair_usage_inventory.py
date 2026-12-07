#!/usr/bin/env python3
"""Inventory of every use the app makes of the Python repair library `decomprepair`, for its move to the Rust library.

    python tools/repair_usage_inventory.py --oracle DIR [--rust DIR] [--md F] [--json F]

`--oracle` is the `decomprepair` package folder of the last Python release (v0.6.716: `src/decomprepair` of its tarball);
without it the installed package is read (found without importing it). `--rust` is a checkout of the pure-Rust crate
(RetroReversing/decomp-repair 0.6.720 and later): its `src/modules/<name>.rs` files and the `"module.function"` arms of
their `dispatch` say which calls have a Rust twin. Nothing is imported or run: everything is read from the source (AST).

What it finds, in `src/` and `tests/`:
- imports: `import decomprepair[.m]`, `from decomprepair import m`, `from decomprepair.m import f`, and the app's alias
  modules (`forks/csource.py`, `arch/mips*.py`, `m2cfix.py`, the `permuter*` names ...: a file whose body is
  `from decomprepair import m` then `sys.modules[__name__] = m`), relative imports included;
- uses: `m.f(...)` (a call), `m.f` passed or stored (a reference: draft_repairs hands `m.variants` to `_generated`),
  a function imported by name, `getattr(m, 'f')`, `monkeypatch.setattr(m, 'f', ...)` and string-named patches;
- string calls: `'decomprepair.m.f'`, `L + 'm.f'` with `L = 'decomprepair.'` (deep_permuter's proposal batches, run in
  the proposal subprocess by app/generation_calls.py) and `('decomprepair.m', 'f')` pairs.

For each library function used it records, from the oracle's source, whether it is a function, a generator, a class or a
constant, its parameters (keyword-only ones and callable inputs such as `resolve`/`symbols`/`read_data`), and whether the
crate has a twin for that exact `module.function`. Modules with no Rust file are the Python-only remainder; for those the
library modules and third-party packages they import (transitively) are listed, which is what a vendored copy must carry.
"""
from __future__ import annotations

import argparse
import ast
import collections
import importlib.util
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LIB = 'decomprepair'
# Library modules that are interfaces of the library rather than repairs.
API_MODULES = {'registry': 'registry', 'rules': 'rules', 'rule_files': 'rules', '_rust_core': 'native', 'native_build': 'native',
               '_native_guard': 'native', '__main__': 'cli', 'compose': 'propose', 'propose': 'propose'}
# Inputs that are Python callables or objects with methods: the C ABI can't carry them.
CALLABLE_PARAMS = {'resolve', 'symbols', 'read_data', 'accept', 'callback', 'judge', 'score', 'compile', 'key', 'progress',
                   'check', 'ask', 'store', 'net', 'reader', 'read', 'lookup', 'emit', 'on_child'}
STRING_CALL = re.compile(r'^decomprepair\.([a-z_][a-z0-9_]*)\.([A-Za-z_][A-Za-z0-9_]*)$')
PARTIAL_CALL = re.compile(r'^([a-z_][a-z0-9_]*)\.([A-Za-z_][A-Za-z0-9_]*)$')


def module_name(path: Path) -> str:
    rel = path.relative_to(ROOT).with_suffix('')
    parts = list(rel.parts)
    if parts[0] == 'src':
        parts = parts[1:]
    if parts[-1] == '__init__':
        parts = parts[:-1]
    return '.'.join(parts)


def resolve_from(current: str, is_package: bool, level: int, module: str | None) -> str:
    if level == 0:
        return module or ''
    base = current.split('.') if is_package else current.split('.')[:-1]
    base = base[:len(base) - (level - 1)] if level > 1 else base
    return '.'.join([*base, *([module] if module else [])])


def find_aliases(files: list[Path]) -> dict[str, str]:
    """{app module name: library module} for the alias files (`sys.modules[__name__] = <library module>`)."""
    aliases = {}
    for path in files:
        if 'src' not in path.relative_to(ROOT).parts[:1]:
            continue
        try:
            tree = ast.parse(path.read_text(encoding='utf-8'))
        except (SyntaxError, UnicodeDecodeError):
            continue
        imported, target = {}, None
        for node in tree.body:
            if isinstance(node, ast.ImportFrom) and node.module == LIB and node.level == 0:
                for alias in node.names:
                    imported[alias.asname or alias.name] = alias.name
            if (isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Subscript)
                    and isinstance(node.value, ast.Name) and ast.unparse(node.targets[0]) == 'sys.modules[__name__]'):
                target = node.value.id
        if target in imported:
            aliases[module_name(path)] = imported[target]
    return aliases


class Oracle:
    """What the Python library's own source says about a module and its names."""

    def __init__(self, folder: Path):
        self.folder = folder
        self.modules = {p.stem for p in folder.glob('*.py')}
        self._trees = {}

    def tree(self, module):
        if module not in self._trees:
            path = self.folder / f'{module}.py'
            try:
                self._trees[module] = ast.parse(path.read_text(encoding='utf-8'))
            except (OSError, SyntaxError):
                self._trees[module] = None
        return self._trees[module]

    def describe(self, module, name):
        tree = self.tree(module)
        if tree is None:
            return {'kind': 'missing-module'}
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
                return {'kind': 'generator' if _yields(node) else 'function', 'params': _params(node.args),
                        'returns': ast.unparse(node.returns) if node.returns else ''}
            if isinstance(node, ast.ClassDef) and node.name == name:
                return {'kind': 'class'}
            if isinstance(node, (ast.Assign, ast.AnnAssign)):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                for target in targets:
                    for item in ast.walk(target):
                        if isinstance(item, ast.Name) and item.id == name:
                            value = node.value
                            kind = 'constant'
                            if isinstance(value, ast.Call) and ast.unparse(value.func).endswith(('compile', 'wrap_variants')):
                                kind = 'pattern' if ast.unparse(value.func).endswith('compile') else 'function'
                            elif isinstance(value, ast.Lambda):
                                kind = 'function'
                            elif isinstance(value, (ast.Name, ast.Attribute)):
                                kind = 'alias'
                            return {'kind': kind}
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                for alias in node.names:
                    if (alias.asname or alias.name.split('.')[0]) == name:
                        return {'kind': 'reexport', 'from': (node.module or '') if isinstance(node, ast.ImportFrom) else alias.name}
        return {'kind': 'unknown'}

    def imports(self, module):
        """(library modules, other top-level packages) this module imports anywhere in its body."""
        tree = self.tree(module)
        lib, other = set(), set()
        if tree is None:
            return lib, other
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                if node.level:
                    if node.module:
                        lib.add(node.module.split('.')[0])
                    else:
                        lib.update(alias.name for alias in node.names if alias.name in self.modules)
                elif node.module and node.module.split('.')[0] == LIB:
                    rest = node.module.split('.')[1:]
                    if rest:
                        lib.add(rest[0])
                    else:
                        lib.update(alias.name for alias in node.names if alias.name in self.modules)
                elif node.module and node.module.split('.')[0] in self.modules:
                    lib.add(node.module.split('.')[0])  # the permuter's files import each other as top-level modules
                elif node.module:
                    other.add(node.module.split('.')[0])
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    top = alias.name.split('.')
                    if top[0] == LIB and len(top) > 1:
                        lib.add(top[1])
                    elif top[0] in self.modules and top[0] not in sys.stdlib_module_names:
                        lib.add(top[0])  # the permuter's files import each other as top-level modules
                    else:
                        other.add(top[0])
        lib.discard(module)
        return lib & self.modules, other


def _yields(function):
    stack = list(function.body)
    while stack:
        node = stack.pop()
        if isinstance(node, (ast.Yield, ast.YieldFrom)):
            return True
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)):
            continue
        stack.extend(ast.iter_child_nodes(node))
    return False


def _params(args: ast.arguments):
    out = []
    positional = [*args.posonlyargs, *args.args]
    defaults = [None] * (len(positional) - len(args.defaults)) + list(args.defaults)
    for arg, default in zip(positional, defaults):
        out.append({'name': arg.arg, 'kind': 'pos', 'default': None if default is None else ast.unparse(default)})
    if args.vararg:
        out.append({'name': args.vararg.arg, 'kind': 'varargs', 'default': None})
    for arg, default in zip(args.kwonlyargs, args.kw_defaults):
        out.append({'name': arg.arg, 'kind': 'kw', 'default': None if default is None else ast.unparse(default)})
    if args.kwarg:
        out.append({'name': args.kwarg.arg, 'kind': 'varkw', 'default': None})
    return out


class Use:
    __slots__ = ('file', 'line', 'module', 'name', 'how', 'callable_args')

    def __init__(self, file, line, module, name, how, callable_args=()):
        self.file, self.line, self.module, self.name, self.how, self.callable_args = file, line, module, name, how, tuple(callable_args)


def _callable_args(call: ast.Call):
    found = [kw.arg for kw in call.keywords if kw.arg in CALLABLE_PARAMS or isinstance(kw.value, ast.Lambda)]
    found += ['<lambda>' for arg in call.args if isinstance(arg, ast.Lambda)]
    return [item for item in found if item]


def scan_file(path: Path, aliases: dict[str, str], oracle: Oracle):
    rel = str(path.relative_to(ROOT))
    try:
        tree = ast.parse(path.read_text(encoding='utf-8'))
    except (SyntaxError, UnicodeDecodeError):
        return [], []
    current, is_package = module_name(path), path.name == '__init__.py'
    modules = {}    # local name -> library module
    functions = {}  # local name -> (library module, name)
    package = set()  # local names bound to the package itself
    imports = []
    prefixes = set()  # local names bound to 'decomprepair.'

    def bind_module(local, libmod, line, how):
        modules[local] = libmod
        imports.append(Use(rel, line, libmod, '', how))

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                parts = alias.name.split('.')
                if parts[0] == LIB:
                    if len(parts) == 1:
                        package.add(alias.asname or LIB)
                        imports.append(Use(rel, node.lineno, '', '', 'import package'))
                    elif alias.asname:
                        bind_module(alias.asname, parts[1], node.lineno, 'import as')
                    else:
                        package.add(LIB)
                        imports.append(Use(rel, node.lineno, parts[1], '', 'import dotted'))
                elif alias.name in aliases and alias.asname:
                    bind_module(alias.asname, aliases[alias.name], node.lineno, 'import alias')
        elif isinstance(node, ast.ImportFrom):
            source = resolve_from(current, is_package, node.level, node.module)
            for alias in node.names:
                local = alias.asname or alias.name
                if source == LIB:
                    if alias.name in oracle.modules:
                        bind_module(local, alias.name, node.lineno, 'from package')
                    else:
                        functions[local] = ('__init__', alias.name)
                        imports.append(Use(rel, node.lineno, '__init__', alias.name, 'from package (name)'))
                elif source.startswith(LIB + '.'):
                    libmod = source.split('.')[1]
                    if alias.name == '*':
                        imports.append(Use(rel, node.lineno, libmod, '*', 'star import'))
                        continue
                    functions[local] = (libmod, alias.name)
                    imports.append(Use(rel, node.lineno, libmod, alias.name, 'from module'))
                elif f'{source}.{alias.name}' in aliases:
                    bind_module(local, aliases[f'{source}.{alias.name}'], node.lineno, 'from alias')
                elif source in aliases:
                    functions[local] = (aliases[source], alias.name)
                    imports.append(Use(rel, node.lineno, aliases[source], alias.name, 'from alias module'))
        elif (isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant) and node.value.value == LIB + '.'):
            prefixes.update(t.id for t in node.targets if isinstance(t, ast.Name))

    uses = []
    parents = {}
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            parents[child] = node

    def called(node):
        parent = parents.get(node)
        return isinstance(parent, ast.Call) and parent.func is node

    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id in modules:
            how = 'call' if called(node) else 'reference'
            extra = _callable_args(parents[node]) if how == 'call' else ()
            uses.append(Use(rel, node.lineno, modules[node.value.id], node.attr, how, extra))
        elif (isinstance(node, ast.Attribute) and isinstance(node.value, ast.Attribute)
              and isinstance(node.value.value, ast.Name) and node.value.value.id in package):
            how = 'call' if called(node) else 'reference'
            uses.append(Use(rel, node.lineno, node.value.attr, node.attr, how))
        elif isinstance(node, ast.Name) and node.id in functions and isinstance(node.ctx, ast.Load):
            how = 'call' if called(node) else 'reference'
            extra = _callable_args(parents[node]) if how == 'call' else ()
            libmod, name = functions[node.id]
            uses.append(Use(rel, node.lineno, libmod, name, how, extra))
        elif isinstance(node, ast.Call):
            func = ast.unparse(node.func)
            args = node.args
            if func in ('getattr', 'hasattr') and len(args) >= 2 and isinstance(args[0], ast.Name) and args[0].id in modules \
                    and isinstance(args[1], ast.Constant) and isinstance(args[1].value, str):
                uses.append(Use(rel, node.lineno, modules[args[0].id], args[1].value, func))
            if func.endswith('setattr') and len(args) >= 2:
                target = args[0]
                if isinstance(target, ast.Name) and target.id in modules and isinstance(args[1], ast.Constant):
                    uses.append(Use(rel, node.lineno, modules[target.id], str(args[1].value), 'patch'))
                elif (isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name) and target.value.id in modules):
                    # monkeypatch.setattr(module.Class, 'method', ...)
                    uses.append(Use(rel, node.lineno, modules[target.value.id], target.attr, 'patch (attribute)'))
                elif isinstance(target, ast.Constant) and isinstance(target.value, str) and (m := STRING_CALL.match(target.value)):
                    uses.append(Use(rel, node.lineno, m[1], m[2], 'patch (string)'))
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and (m := STRING_CALL.match(node.value)):
            uses.append(Use(rel, node.lineno, m[1], m[2], 'string call'))
        elif (isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add) and isinstance(node.left, ast.Name)
              and node.left.id in prefixes and isinstance(node.right, ast.Constant) and isinstance(node.right.value, str)
              and (m := PARTIAL_CALL.match(node.right.value))):
            uses.append(Use(rel, node.lineno, m[1], m[2], 'string call'))
        elif (isinstance(node, ast.Tuple) and len(node.elts) == 2 and all(isinstance(e, ast.Constant) for e in node.elts)
              and isinstance(node.elts[0].value, str) and re.fullmatch(LIB + r'\.[a-z_][a-z0-9_]*', node.elts[0].value)
              and isinstance(node.elts[1].value, str)):
            uses.append(Use(rel, node.lineno, node.elts[0].value.split('.')[1], node.elts[1].value, 'string call'))
    return imports, uses


ARITY = {}  # 'module.function' -> the most arguments its arm reads (a[N] + 1), filled by rust_twins


def arm_arity(module, text):
    """{'module.function': arguments the arm reads}: the highest `a[N]` / `a.get(N)` between its name and the next arm's."""
    start = text.find('pub fn dispatch')
    if start < 0:
        return {}
    body = text[start:]
    marks = [(m.start(), m.group(1)) for m in re.finditer(r'"(' + re.escape(module) + r'\.[A-Za-z_][A-Za-z0-9_]*)"', body)]
    out = {}
    for index, (at, name) in enumerate(marks):
        end = len(body)
        for later, other in marks[index + 1:]:
            between = body[at:later]
            if '=>' in between:  # the next arm (names joined by | share one)
                end = later
                break
        segment = body[at:end]
        reads = [int(n) for n in re.findall(r'\ba\[(\d+)\]', segment)] + [int(n) for n in re.findall(r'\ba\.get\((\d+)\)', segment)]
        slices = [int(n) for n in re.findall(r'\ba\[\.\.(\d+)\]', segment)]
        width = max([r + 1 for r in reads] + [n for n in slices] + [0])
        out[name] = max(out.get(name, 0), width)
    # names that share one arm (`"a.x" | "a.y" => ...`) take the arm's width
    return out


def rust_twins(folder: Path):
    """({module with a Rust file}, {'module.function' with a dispatch arm}, {registry module}, {module routed by prefix}).

    A module whose `dispatch` strips its own `module.` prefix answers names of another shape than the Python's functions
    (target_edge_repairs: one name per repair, where Python's `variants` takes function objects): `reshaped`."""
    modules_dir = folder / 'src' / 'modules'
    files, arms, reshaped = set(), set(), set()
    for path in modules_dir.glob('*.rs'):
        files.add(path.stem)
        text = path.read_text(encoding='utf-8', errors='replace')
        if f'strip_prefix("{path.stem}.")' in text:
            reshaped.add(path.stem)
        for m in re.finditer(r'"(' + re.escape(path.stem) + r')\.([A-Za-z_][A-Za-z0-9_]*)"', text):
            arms.add(f'{m[1]}.{m[2]}')
        ARITY.update(arm_arity(path.stem, text))
    registry = {}
    data = folder / 'src' / 'registry_data.rs'
    if data.is_file():
        text = data.read_text(encoding='utf-8', errors='replace')
        registry = {m[1] for m in re.finditer(r'module:\s*"([a-z0-9_]+)"', text)}
    return files, arms, registry, reshaped


def inventory(oracle_dir: Path, rust_dir: Path | None):
    oracle = Oracle(oracle_dir)
    files = sorted(p for top in ('src', 'tests') for p in (ROOT / top).rglob('*.py') if '__pycache__' not in p.parts)
    files = [p for p in files if 'vendor' not in p.relative_to(ROOT).parts]
    aliases = find_aliases(files)
    all_imports, all_uses = [], []
    for path in files:
        imports, uses = scan_file(path, aliases, oracle)
        all_imports += imports
        all_uses += uses
    rust_files, rust_arms, registry, reshaped = rust_twins(rust_dir) if rust_dir else (set(), set(), set(), set())

    by_function = collections.defaultdict(lambda: collections.Counter())
    sites = collections.defaultdict(lambda: collections.Counter())
    callable_sites = collections.defaultdict(set)
    for use in all_uses:
        if not use.name:
            continue
        key = (use.module, use.name)
        scope = 'tests' if use.file.startswith('tests') else 'src'
        by_function[key][f'{scope}:{use.how}'] += 1
        sites[key][use.file] += 1
        if use.callable_args:
            callable_sites[key].update(use.callable_args)

    functions = []
    for (module, name), counts in sorted(by_function.items()):
        described = oracle.describe(module, name) if module in oracle.modules else {'kind': 'not-in-library'}
        params = described.get('params', [])
        category = ('variants' if name == 'variants' else API_MODULES.get(module)
                    or ('permuter' if module.startswith('permuter') else 'helper'))
        if described['kind'] in ('constant', 'pattern', 'class', 'alias', 'reexport') and category in ('helper', 'variants'):
            category = 'attribute'
        arm = f'{module}.{name}'
        twin = ('yes' if arm in rust_arms else 'reshaped' if module in reshaped else 'module only' if module in rust_files
                else 'no') if rust_dir else '?'
        positional = [p for p in params if p['kind'] in ('pos', 'kw')]
        if twin == 'yes' and ARITY.get(arm, 0) > len(positional) and described['kind'] in ('function', 'generator'):
            twin = 'reshaped'  # the arm reads more arguments than the Python takes: a callback or object became tables
        if twin == 'yes' and (set(p['name'] for p in params) & CALLABLE_PARAMS or callable_sites[(module, name)]):
            twin = 'yes, callable inputs as tables'  # the arm takes precomputed answers where Python took a function
        if twin != 'yes' and name == 'FAMILIES' and module in registry:
            twin = 'registry'
        functions.append({
            'module': module, 'name': name, 'category': category, 'kind': described['kind'],
            'src_calls': counts['src:call'], 'src_refs': sum(v for k, v in counts.items() if k.startswith('src:') and k != 'src:call' and 'string' not in k),
            'test_uses': sum(v for k, v in counts.items() if k.startswith('tests:')),
            'patches': sum(v for k, v in counts.items() if 'patch' in k),
            'string_calls': sum(v for k, v in counts.items() if k.startswith('src:') and 'string' in k),
            'files': sorted(sites[(module, name)]), 'params': params,
            'callable_params': sorted({p['name'] for p in params if p['name'] in CALLABLE_PARAMS} | callable_sites[(module, name)]),
            'keyword_only': [p['name'] for p in params if p['kind'] == 'kw'],
            'twin': twin, 'rust_arity': ARITY.get(arm),
        })

    used_modules = sorted({f['module'] for f in functions} | {i.module for i in all_imports if i.module})
    modules = []
    for module in used_modules:
        lib_imports, other = oracle.imports(module) if module in oracle.modules else (set(), set())
        modules.append({'module': module, 'in_library': module in oracle.modules, 'rust_file': module in rust_files,
                        'imports': sorted(lib_imports), 'packages': sorted(p for p in other if p not in sys.stdlib_module_names),
                        'import_sites': sum(1 for i in all_imports if i.module == module)})

    # the Python-only remainder: used modules with no Rust file, and the library modules they pull in
    python_only = sorted(m['module'] for m in modules if m['in_library'] and not m['rust_file'] and m['module'] not in API_MODULES)
    closure, stack = set(), list(python_only)
    while stack:
        module = stack.pop()
        if module in closure:
            continue
        closure.add(module)
        stack.extend(oracle.imports(module)[0])
    vendor = []
    for module in sorted(closure):
        lib_imports, other = oracle.imports(module)
        vendor.append({'module': module, 'rust_file': module in rust_files, 'imports': sorted(lib_imports),
                       'packages': sorted(p for p in other if p not in sys.stdlib_module_names),
                       'lines': len((oracle_dir / f'{module}.py').read_text(encoding='utf-8').splitlines())})
    files_importing = sorted({i.file for i in all_imports})
    star = sorted({i.module for i in all_imports if i.name == '*'})
    return {'aliases': aliases, 'star_imported': star, 'functions': functions, 'modules': modules, 'python_only': python_only, 'vendor': vendor,
            'files_importing': files_importing,
            'import_count': len(all_imports), 'rust_dir': str(rust_dir) if rust_dir else None}


def markdown(data) -> str:
    functions = data['functions']
    src = [f for f in functions if f['src_calls'] or f['src_refs'] or f['string_calls']]
    files_src = [f for f in data['files_importing'] if f.startswith('src')]
    files_tests = [f for f in data['files_importing'] if f.startswith('tests')]
    out = ['# decomprepair usage inventory', '',
           'Generated by `tools/repair_usage_inventory.py` (AST, nothing imported). Library: the last Python release, v0.6.716. ',
           f'Rust twins read from a decomp-repair checkout\'s `src/modules/*.rs` dispatch arms ({"given" if data["rust_dir"] else "not given"}).',
           '', '## Summary', '',
           f'- files that import the library (directly or through an alias module): {len(files_src)} in src/, {len(files_tests)} in tests/',
           f'- import statements: {data["import_count"]}; alias modules in the app: {len(data["aliases"])}',
           f'- distinct library names used: {len(functions)} ({len(src)} by src/), in {len(data["modules"])} library modules']
    cat = collections.Counter()
    twin = collections.Counter()
    for f in src:
        cat[f['category']] += 1
        twin[(f['category'], f['twin'])] += 1
    out.append('')
    out.append('| category (src/ uses) | names | Rust twin: same call | callables as tables | reshaped | module only | no Rust file '
               '| src call sites | src references | string calls |')
    out.append('|---|---|---|---|---|---|---|---|---|---|')
    for c in sorted(cat):
        rows = [f for f in src if f['category'] == c]
        out.append(f"| {c} | {cat[c]} | {twin[(c, 'yes')] + twin[(c, 'registry')]} | {twin[(c, 'yes, callable inputs as tables')]} | "
                   f"{twin[(c, 'reshaped')]} | {twin[(c, 'module only')]} | {twin[(c, 'no')]} | "
                   f"{sum(f['src_calls'] for f in rows)} | {sum(f['src_refs'] for f in rows)} | {sum(f['string_calls'] for f in rows)} |")
    kinds = collections.Counter(f['kind'] for f in src)
    out += ['', 'Kinds of the names src/ uses: ' + ', '.join(f'{k} {v}' for k, v in kinds.most_common()) + '.', '']
    gens = [f for f in src if f['kind'] == 'generator']
    cb = [f for f in src if f['callable_params']]
    kw = [f for f in src if f['keyword_only']]
    out += [f'- generators (callers may rely on laziness): {len(gens)}: ' + ', '.join(f"`{f['module']}.{f['name']}`" for f in gens),
            f'- take a Python callable or object (resolve, symbols, read_data, accept, ...): {len(cb)}: '
            + ', '.join(f"`{f['module']}.{f['name']}` ({', '.join(f['callable_params'])})" for f in cb),
            f'- have keyword-only parameters: {len(kw)}', '']
    missing = [f for f in src if f['twin'] in ('module only', 'no', 'reshaped') and f['category'] not in ('permuter', 'native', 'cli', 'attribute')]
    out += ['## Used by src/ and not answered by the Rust crate', '',
            'A callable the app uses whose exact `module.function` has no dispatch arm (`module only`: the module is ported but not this '
            'function) or whose module has no Rust file (`no`). Attributes (constants, patterns, classes) are listed separately below.', '',
            '| module.function | kind | twin | src calls | src refs | strings | files |', '|---|---|---|---|---|---|---|']
    for f in missing:
        out.append(f"| `{f['module']}.{f['name']}` | {f['kind']} | {f['twin']} | {f['src_calls']} | {f['src_refs']} | {f['string_calls']} | "
                   + ', '.join(Path(x).name for x in f['files'][:4]) + (' ...' if len(f['files']) > 4 else '') + ' |')
    attrs = [f for f in src if f['category'] == 'attribute']
    out += ['', '## Attributes (not callables) src/ reads', '',
            '| module.name | kind | twin | uses | files |', '|---|---|---|---|---|']
    for f in attrs:
        out.append(f"| `{f['module']}.{f['name']}` | {f['kind']} | {f['twin']} | {f['src_calls'] + f['src_refs']} | "
                   + ', '.join(Path(x).name for x in f['files'][:4]) + (' ...' if len(f['files']) > 4 else '') + ' |')
    api = [f for f in functions if f['category'] in ('registry', 'rules', 'native', 'cli', 'propose')]
    out += ['', '## Library interfaces (registry, rules, native build, CLI)', '',
            '| module.name | twin | src calls | src refs | test uses | files |', '|---|---|---|---|---|---|']
    for f in api:
        out.append(f"| `{f['module']}.{f['name']}` | {f['twin']} | {f['src_calls']} | {f['src_refs']} | {f['test_uses']} | "
                   + ', '.join(Path(x).name for x in f['files'][:5]) + (' ...' if len(f['files']) > 5 else '') + ' |')
    out += ['', '## Python-only remainder (to vendor)', '',
            'Library modules src/ or tests/ import that have no Rust file, plus every library module they import (transitively). '
            'This is the set a frozen copy under `src/decompnet/vendor/` must hold.', '',
            '| module | lines | imports (library) | packages | Rust file |', '|---|---|---|---|---|']
    for v in data['vendor']:
        out.append(f"| `{v['module']}` | {v['lines']} | {', '.join(v['imports']) or '-'} | {', '.join(v['packages']) or '-'} | "
                   f"{'yes' if v['rust_file'] else 'no'} |")
    out += ['', '## Alias modules in the app', '', '| app module | library module |', '|---|---|']
    for app, lib in sorted(data['aliases'].items()):
        out.append(f'| `{app}` | `{lib}` |')
    out += ['', '## Every name used, by module', '',
            'Counts: `calls` direct calls in src/, `refs` other src/ uses (passed as a value, getattr), `str` string-named calls '
            '(run in the proposal subprocess), `tests` uses in tests/, `patch` monkeypatches. `twin`: `yes` the crate has the arm, '
            '`module only` the module is ported but not this name, `no` no Rust file.', '',
            '| module | name | category | kind | calls | refs | str | tests | patch | twin |', '|---|---|---|---|---|---|---|---|---|---|']
    for f in functions:
        out.append(f"| {f['module']} | {f['name']} | {f['category']} | {f['kind']} | {f['src_calls']} | {f['src_refs']} | "
                   f"{f['string_calls']} | {f['test_uses']} | {f['patches']} | {f['twin']} |")
    return '\n'.join(out) + '\n'


def installed_oracle() -> Path | None:
    spec = importlib.util.find_spec(LIB)
    places = list(spec.submodule_search_locations or []) if spec else []
    return Path(places[0]) if places else None


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--oracle', type=Path, help='the decomprepair package folder of v0.6.716 (default: the installed one)')
    parser.add_argument('--rust', type=Path, help='a decomp-repair (Rust) checkout')
    parser.add_argument('--md', type=Path)
    parser.add_argument('--json', type=Path)
    args = parser.parse_args(argv)
    oracle = args.oracle or installed_oracle()
    if oracle is None:
        parser.error('no --oracle given and no decomprepair installed')
    data = inventory(oracle, args.rust)
    if args.json:
        args.json.write_text(json.dumps(data, indent=1), encoding='utf-8')
    if args.md:
        args.md.write_text(markdown(data), encoding='utf-8')
    src = [f for f in data['functions'] if f['src_calls'] or f['src_refs'] or f['string_calls']]
    print(f"{len(data['files_importing'])} files import it; {len(data['functions'])} names used ({len(src)} by src/); "
          f"{len(data['python_only'])} used modules have no Rust file; vendor closure {len(data['vendor'])} modules")
    return 0


if __name__ == '__main__':
    sys.exit(main())
