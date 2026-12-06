"""Check which hand-wired decomp-repair modules have a Rust twin that answers like their Python, and write app/rust_twins.json.

    uv run python tools/verify_rust_twins.py [--home ~/Decomp-RetroReversing-dev] [--functions 90] [--per-project 6]

It reads open functions' current C from the home's project databases read-only (`?mode=ro`), runs the draft pass on them
in Python (DECOMP_RUST_TWINS=0), records every hand-wired module's real call and answer, asks the module's Rust twin
(`_rust_core.call('<module>.variants', ...)`) the same, and times both. A module whose Rust equalled its Python on every
recorded call it answers (at least `--minimum` calls; a call the Rust declines, `NotImplemented`, runs the Python as the pass
does and is counted in the report, so a twin that still hands part of its work back is routed too) is listed with the SHA-256 of its Python file and `route`d: speed does not
decide, only equality (the library's Rust is optimised separately). `--report FILE` also writes why every other module
that was called is not listed (no twin, a different answer, too few calls) with its call count, for the porting backlog.
Nothing about the games is written: only module names, hashes and flags.
Run it again after bumping decomprepair: a twin whose Python file changed is dropped until it is checked again."""
import argparse
import collections
import copy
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
            # the project's current C header, as the pass reads it (a family reads its types and macros); stored zlib-packed
            row = db.execute('SELECT payload FROM header_blobs WHERE hash=(SELECT header_hash FROM context_history '
                             "WHERE project_id=? AND unit='' ORDER BY version DESC LIMIT 1)", (pid,)).fetchone()
            header = zlib.decompress(row[0]).decode() if row else ''
        except (sqlite3.Error, zlib.error, UnicodeDecodeError):
            header = ''
        try:
            rows = db.execute("SELECT name, asm, best_source FROM functions WHERE project_id=? AND status='open' AND "
                              "best_source IS NOT NULL AND n_insns BETWEEN 15 AND 250 ORDER BY random() LIMIT ?",
                              (pid, per_project)).fetchall()
        except sqlite3.Error:
            continue
        for name, asm, source in rows:
            source = text(source)
            if source:
                out.append(dict(name=name, asm=text(asm), source=source, arch=arch, header=header))
        if len(out) >= functions:
            break
    return out[:functions]


def record(functions):
    from decompnet.app import draft_repairs, rust_twins
    calls = collections.defaultdict(list)
    for key, module in list(sys.modules.items()):
        if not key.startswith('decomprepair.') or not callable(getattr(module, 'variants', None)):
            continue
        function = module.variants
        try:
            signature = inspect.signature(function)
        except (TypeError, ValueError):
            continue
        if any(p.kind not in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD, p.KEYWORD_ONLY) for p in signature.parameters.values()):
            continue

        def recorded(*args, _function=function, _name=key[13:], _signature=signature, **kwargs):
            # Copies, taken around the call: the pass edits the lists it is handed and the answers it gets back, and a
            # replay of the mutated objects would compare Rust against what the pass later made of the answer.
            keep = len(calls[_name]) < 400
            if keep:
                bound = _signature.bind(*args, **kwargs)
                bound.apply_defaults()
                recorded_args = copy.deepcopy(rust_twins.ordered(_signature, bound))
            started = time.perf_counter()
            answer = _function(*args, **kwargs)
            if keep:
                calls[_name].append((recorded_args, copy.deepcopy(answer), time.perf_counter() - started))
            return answer
        module.variants = recorded
    for item in functions:
        try:
            draft_repairs._variants(item['source'], item['name'], item['arch'], item['asm'], (), None, limit=None,
                                    header=item.get('header', ''))
        except Exception as error:   # a module that raises on this function (a Python bug) ends that function's pass only
            print(f'{item["name"]}: the draft pass raised {type(error).__name__}: {error}', file=sys.stderr)
    return calls


def plain(value):
    return [plain(item) for item in value] if isinstance(value, (list, tuple)) else value


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--home', default='~/Decomp-RetroReversing-dev')
    parser.add_argument('--functions', type=int, default=90)
    parser.add_argument('--per-project', type=int, default=6)
    parser.add_argument('--minimum', type=int, default=20)
    parser.add_argument('--report')
    options = parser.parse_args()
    sys.setrecursionlimit(10000)
    from decomprepair import _rust_core
    if not _rust_core.available():
        sys.exit('The Rust repair library is not installed: nothing to check.')
    functions = sample(options.home, options.functions, options.per_project)
    twins, report = {}, {}
    for name, cases in sorted(record(functions).items()):
        python = sum(case[2] for case in cases)
        same, why, fallbacks = True, 'ok', 0
        if len(cases) < options.minimum:
            same, why = False, 'too few calls'
        for args, answer, _ in cases if same else ():
            got = _rust_core.call(f'{name}.variants', *args)
            if got is NotImplemented:
                fallbacks += 1   # the Rust declines (a panic, an argument the wire cannot carry): the pass runs the Python
                continue
            if plain(got) != plain(answer):
                same, why = False, 'different answer'
                break
        if same and fallbacks == len(cases):
            same, why = False, 'no twin'
        report[name] = dict(calls=len(cases), declined=fallbacks, python_seconds=round(python, 3), status=why)
        if same:
            source = Path(sys.modules[f'decomprepair.{name}'].__file__).read_bytes()
            twins[name] = dict(sha256=hashlib.sha256(source).hexdigest(), route=True)
    note = (f'decomp-repair twins whose Rust answer equalled the Python one on every recorded call ({len(functions)} open functions); '
            f'every one is routed to Rust. tools/verify_rust_twins.py makes this file.')
    TABLE.write_text(json.dumps(dict(note=note, twins=twins), indent=1, sort_keys=True) + '\n', encoding='utf-8')
    if options.report:
        Path(options.report).write_text(json.dumps(report, indent=1, sort_keys=True), encoding='utf-8')
    print(f'{len(twins)} twins, {sum(t["route"] for t in twins.values())} routed: {TABLE}')


if __name__ == '__main__':
    main()
