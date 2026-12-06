"""Check which hand-wired decomp-repair modules have a Rust twin that answers like their Python, and write app/rust_twins.json.

    uv run python tools/verify_rust_twins.py [--home ~/Decomp-RetroReversing-dev] [--functions 90] [--per-project 6]

It reads open functions' current C from the home's project databases read-only (`?mode=ro`), runs the draft pass on them
in Python (DECOMP_RUST_TWINS=0), records every hand-wired module's real call and answer, asks the module's Rust twin
(`_rust_core.call('<module>.variants', ...)`) the same, and times both. A module whose Rust equalled its Python on every
recorded call (at least `--minimum` of them) is listed with the SHA-256 of its Python file; it is `route`d when its Rust
was no more than `--slower` times slower in all. Nothing about the games is written: only module names, hashes and flags.
Run it again after bumping decomprepair: a twin whose Python file changed is dropped until it is checked again."""
import argparse
import collections
import hashlib
import inspect
import json
import os
import sqlite3
import sys
import time
import zlib
from pathlib import Path

os.environ['DECOMP_RUST_TWINS'] = '0'
TABLE = Path(__file__).resolve().parent.parent / 'src' / 'decompnet' / 'app' / 'rust_twins.json'


def sample(home, functions, per_project):
    folder = Path(home).expanduser() / '.decomp'
    main = sqlite3.connect(f'file:{folder / "decomp.db"}?mode=ro', uri=True)
    out = []
    for pid, config in main.execute('SELECT id, config FROM projects'):
        path = folder / 'project-databases' / f'{pid}.sqlite3'
        if not path.exists():
            continue
        try:
            arch = json.loads(config or '{}').get('arch') or 'mips'
        except ValueError:
            arch = 'mips'
        db = sqlite3.connect(f'file:{path}?mode=ro', uri=True)

        def text(value, db=db):
            if value is None or isinstance(value, str):
                return value or ''
            row = db.execute('SELECT payload FROM text_payloads WHERE hash=?', (value.hex(),)).fetchone()
            return zlib.decompress(row[0]).decode() if row else ''
        try:
            rows = db.execute("SELECT name, asm, best_source FROM functions WHERE project_id=? AND status='open' AND "
                              "best_source IS NOT NULL AND n_insns BETWEEN 15 AND 250 ORDER BY random() LIMIT ?",
                              (pid, per_project)).fetchall()
        except sqlite3.Error:
            continue
        for name, asm, source in rows:
            source = text(source)
            if source:
                out.append(dict(name=name, asm=text(asm), source=source, arch=arch))
        if len(out) >= functions:
            break
    return out[:functions]


def record(functions):
    from decompnet.app import draft_repairs
    calls = collections.defaultdict(list)
    for key, module in list(sys.modules.items()):
        if not key.startswith('decomprepair.') or not callable(getattr(module, 'variants', None)):
            continue
        function = module.variants
        try:
            signature = inspect.signature(function)
        except (TypeError, ValueError):
            continue
        if any(p.kind not in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD) for p in signature.parameters.values()):
            continue

        def recorded(*args, _function=function, _name=key[13:], _signature=signature, **kwargs):
            started = time.perf_counter()
            answer = _function(*args, **kwargs)
            if len(calls[_name]) < 400:
                bound = _signature.bind(*args, **kwargs)
                bound.apply_defaults()
                calls[_name].append((tuple(bound.args), answer, time.perf_counter() - started))
            return answer
        module.variants = recorded
    for item in functions:
        draft_repairs._variants(item['source'], item['name'], item['arch'], item['asm'], (), None, limit=None)
    return calls


def plain(value):
    return [plain(item) for item in value] if isinstance(value, (list, tuple)) else value


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--home', default='~/Decomp-RetroReversing-dev')
    parser.add_argument('--functions', type=int, default=90)
    parser.add_argument('--per-project', type=int, default=6)
    parser.add_argument('--minimum', type=int, default=20)
    parser.add_argument('--slower', type=float, default=1.25)
    options = parser.parse_args()
    sys.setrecursionlimit(10000)
    from decomprepair import _rust_core
    if not _rust_core.available():
        sys.exit('The Rust repair library is not installed: nothing to check.')
    functions = sample(options.home, options.functions, options.per_project)
    twins = {}
    for name, cases in sorted(record(functions).items()):
        python = sum(case[2] for case in cases)
        rust, same = 0.0, len(cases) >= options.minimum
        for args, answer, _ in cases:
            started = time.perf_counter()
            got = _rust_core.call(f'{name}.variants', *args)
            rust += time.perf_counter() - started
            if got is NotImplemented or plain(got) != plain(answer):
                same = False
                break
        if same:
            source = Path(sys.modules[f'decomprepair.{name}'].__file__).read_bytes()
            twins[name] = dict(sha256=hashlib.sha256(source).hexdigest(), route=rust <= options.slower * python + 0.01)
    note = (f'decomp-repair twins whose Rust answer equalled the Python one on every recorded call ({len(functions)} open functions); '
            f'route: no more than {int((options.slower - 1) * 100)}% slower in Rust. tools/verify_rust_twins.py makes this file.')
    TABLE.write_text(json.dumps(dict(note=note, twins=twins), indent=1, sort_keys=True) + '\n', encoding='utf-8')
    print(f'{len(twins)} twins, {sum(t["route"] for t in twins.values())} routed: {TABLE}')


if __name__ == '__main__':
    main()
