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
Run it again after bumping decomprepair: a twin whose Python file changed is dropped until it is checked again.

Widening the evidence (the pass only calls a module its gates let through, so many were never called):
  --per-project N --seed S   a seeded sample of N open functions from every project of the home (all of them, not the first few)
  --sweep                    also call every hand-wired module directly on each sampled function with the arguments the pass has
                             (source, name, header, arch, asm; flags and the rest by default), gates or not: real functions, real
                             headers, real assembly. `--arches mips,arm,ppc,x86` repeats it with each arch (the C is the same, the
                             module's arch branches are exercised on it)
  --corpus DIR [--mutate N]  also replay the library's recorded corpus (decomp-repair tests/golden/modules): inputs where a repair
                             fires, including the `rows` modules the pass cannot call without a compile, answered by the INSTALLED Python
                             here and by the Rust, never by the recorded answers
  --modules A,B / --modules-file F, --shard I/N   check only these (the verifier's sweep and corpus are per module, so shards run apart)
  --results FILE             write each module's outcome (and its Python SHA-256); `--combine F1,F2,...` builds the table from such files
                             without running anything, and `--merge` keeps the earlier table's twins whose Python file is unchanged
A module is routed when no case differs and either at least `--minimum` real calls (the pass and `--sweep`) were answered, or at least
`--corpus-minimum` corpus cases (the library's inputs and `--mutate` edits of them) were answered, at least one input and three cases
non-empty; the table says which (`evidence`)."""
import argparse
import collections
import copy
import hashlib
import inspect
import json
import os
import random
import re
import signal
import sqlite3
import sys
import time
import zlib
from pathlib import Path

os.environ['DECOMP_RUST_TWINS'] = '0'
ROOT = Path(__file__).resolve().parent.parent
TABLE = ROOT / 'src' / 'decompnet' / 'app' / 'rust_twins.json'
APP_FILES = ('draft_repairs', 'diff_gated_repairs', 'deep_permuter')
CALL_LIMIT = 15   # seconds one swept call may take in Python before it is left out (a backtracking regex)
INT_PARAMS = {'limit', 'int_bits', 'max_bytes', 'minimum', 'depth', '_depth', 'offset', 'seed', 'depths', 'part', 'near'}


def sample(home, functions, per_project, seed=0, low=15, high=250):
    """Open functions with a saved best C, `per_project` from each project (a seeded random pick), every project once before any
    gets a second round: the first projects of the home no longer decide what is sampled."""
    folder = Path(home).expanduser() / '.decomp'
    main = sqlite3.connect(f'file:{folder / "decomp.db"}?mode=ro', uri=True)
    rng = random.Random(seed)
    projects = main.execute('SELECT id, config FROM projects').fetchall()
    rng.shuffle(projects)
    per = {}
    for pid, config in projects:
        path = folder / 'project-databases' / f'{pid}.sqlite3'
        if not path.exists():
            continue
        try:
            conf = json.loads(config or '{}')
        except ValueError:
            conf = {}
        arch = conf.get('arch') or 'mips'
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
                              "best_source IS NOT NULL AND n_insns BETWEEN ? AND ?", (pid, low, high)).fetchall()
        except sqlite3.Error:
            continue
        rng.shuffle(rows)
        found = []
        for name, asm, source in rows[:per_project]:
            source = text(source)
            if source:
                found.append(dict(name=name, asm=text(asm), source=source, arch=arch, header=header))
        if found:
            per[pid] = found
    out = []
    for round_ in range(per_project):
        for found in per.values():
            if round_ < len(found):
                out.append(found[round_])
    return out[:functions]


def handwired():
    """The modules the app's draft pass, diff-gated router and Deep Permuter call by hand (`module.variants`, `.store_tails`...)."""
    names = set()
    for stem in APP_FILES:
        text = (ROOT / 'src' / 'decompnet' / 'app' / f'{stem}.py').read_text(encoding='utf-8')
        names |= set(re.findall(r'\b([a-z_0-9]+)\.(?:[a-z_]*variants|store_tails|scalar_tails)\b', text))
    return names


def variants_modules():
    import importlib
    import pkgutil

    import decomprepair
    out = {}
    for info in pkgutil.iter_modules(decomprepair.__path__):
        try:
            module = importlib.import_module('decomprepair.' + info.name)
        except Exception:
            continue
        function = getattr(module, 'variants', None)
        if not callable(function):
            continue
        try:
            signature = inspect.signature(function)
        except (TypeError, ValueError):
            continue
        if any(p.kind not in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD, p.KEYWORD_ONLY) for p in signature.parameters.values()):
            continue
        out[info.name] = (module, function, signature)
    return out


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
                calls[_name].append(('pass', recorded_args, copy.deepcopy(answer), time.perf_counter() - started))
            return answer
        module.variants = recorded
    for item in functions:
        try:
            draft_repairs._variants(item['source'], item['name'], item['arch'], item['asm'], (), None, limit=None,
                                    header=item.get('header', ''))
        except Exception as error:   # a module that raises on this function (a Python bug) ends that function's pass only
            print(f'{item["name"]}: the draft pass raised {type(error).__name__}: {error}', file=sys.stderr)
    return calls


def table_resolver(table):
    known = {name: address for name, address in table}
    return lambda symbol: known.get(symbol)


def python_call(function, signature, args):
    """`function(*args)` with the keyword-only parameters passed by name (`args` is in signature order, as the wire has it)."""
    positional, keywords = [], {}
    for parameter, value in zip(signature.parameters.values(), args):
        if parameter.name == 'resolve' and isinstance(value, list):
            value = table_resolver(value)   # the wire carries the symbol table; the Python takes a callable over it
        if parameter.kind is parameter.KEYWORD_ONLY:
            keywords[parameter.name] = value
        else:
            positional.append(value)
    return function(*positional, **keywords)


class Slow(Exception):
    pass


def _alarm(signum, frame):
    raise Slow()


def sweep(functions, modules, arches, calls, skipped):
    """Call each module's `variants` directly on each function, as the pass would with the same names: the arguments the pass
    holds (source, name, header, arch, asm) and the defaults for the rest. A module that needs more (diff `rows`, a `resolve`
    callback, `evidence`...) cannot be swept: `skipped` says which argument. A call over CALL_LIMIT seconds is left out."""
    from decompnet.app import rust_twins
    signal.signal(signal.SIGALRM, _alarm)
    for name, (module, function, signature) in sorted(modules.items()):
        context = {'source', 'name', 'header', 'asm', 'arch'}
        missing = [p.name for p in signature.parameters.values()
                   if p.name not in context and p.default is inspect.Parameter.empty]
        if missing:
            skipped[name] = 'needs ' + ','.join(missing)
            continue
        wants_arch = 'arch' in signature.parameters
        for item in functions:
            for arch in (arches if wants_arch else arches[:1]):
                values = dict(item, arch=arch if wants_arch else item['arch'])
                kwargs = {p: values[p] for p in signature.parameters if p in context}
                bound = signature.bind(**kwargs)
                bound.apply_defaults()
                args = copy.deepcopy(rust_twins.ordered(signature, bound))
                started = time.perf_counter()
                signal.setitimer(signal.ITIMER_REAL, CALL_LIMIT)
                try:
                    answer = python_call(function, signature, copy.deepcopy(args))
                except Slow:
                    continue
                except Exception:
                    continue   # the Python raised: the pass would have skipped the family; nothing to compare
                finally:
                    signal.setitimer(signal.ITIMER_REAL, 0)
                calls[name].append(('sweep', args, copy.deepcopy(answer), time.perf_counter() - started))


def _atom(text, name, default):
    if text == 'none':
        return None
    if text.startswith('['):
        return [_atom(part, None, None) for part in _split(text[1:-1])] if text != '[]' else []
    if isinstance(default, bool) or name in ('big_endian', 'indirect', 'require_evidence', 'every_deref', 'include_exact_only', 'mapped_only'):
        return text == '1'
    if isinstance(default, int) or name in INT_PARAMS:
        return int(text)
    if text == '-':
        return ''
    return ''.join(chr(int(h, 16)) for h in text.split('.'))


def _rows(text):
    """Diff rows as the app builds them: tuples (a module tests `('o', '', text) in rows`, which a list never equals)."""
    value = _atom(text, 'rows', None)
    return [tuple(row) for row in value] if isinstance(value, list) else value


def _table(text):
    """A symbol table on the wire, `[[name,address],...]`, or `none`."""
    if text == 'none':
        return None
    rows = [_split(item[1:-1]) for item in _split(text[1:-1])] if text != '[]' else []
    return [[_atom(name, None, None), int(address)] for name, address in rows]


def _split(inner):
    out, depth, start = [], 0, 0
    for i, c in enumerate(inner):
        if c == '[':
            depth += 1
        elif c == ']':
            depth -= 1
        elif c == ',' and depth == 0:
            out.append(inner[start:i])
            start = i + 1
    out.append(inner[start:])
    return out


def _mutate_text(text, rng):
    """One small edit of C or assembly text: a line dropped, doubled or swapped with its neighbour, a number moved by one, a
    type word or an identifier changed. Most mutants fire nothing; the ones that fire are where a twin's edge cases show."""
    lines = text.split('\n')
    kind = rng.randrange(6)
    if kind <= 2 and len(lines) > 2:
        at = rng.randrange(len(lines) - 1)
        if kind == 0:
            del lines[at]
        elif kind == 1:
            lines.insert(at, lines[at])
        else:
            lines[at], lines[at + 1] = lines[at + 1], lines[at]
        return '\n'.join(lines)
    if kind == 3:
        numbers = list(re.finditer(r'\b\d+\b', text))
        if numbers:
            m = rng.choice(numbers)
            return text[:m.start()] + str(int(m[0]) + rng.choice((-1, 1, 4, 8))) + text[m.end():]
    if kind == 4:
        words = list(re.finditer(r'\b(?:s8|u8|s16|u16|s32|u32|f32|int|char|short|float)\b', text))
        if words:
            m = rng.choice(words)
            return text[:m.start()] + rng.choice(('s8', 'u8', 's16', 'u16', 's32', 'u32', 'f32')) + text[m.end():]
    names = list(re.finditer(r'\b[A-Za-z_]\w{2,}\b', text))
    if names:
        m = rng.choice(names)
        return text.replace(m[0], m[0] + '_x') if rng.random() < .5 else text[:m.start()] + text[m.end():]
    return text


def mutants(args, signature, count, rng):
    """`count` edited copies of a recorded call: one string argument (the C or assembly) edited, or one `rows` entry dropped."""
    parameters = list(signature.parameters)
    for _ in range(count):
        copy_ = copy.deepcopy(args)
        choices = [i for i, value in enumerate(copy_) if isinstance(value, str) and len(value) > 20 and parameters[i] != 'name']
        rows = [i for i, name in enumerate(parameters) if name == 'rows' and isinstance(copy_[i], list) and copy_[i]]
        if rows and (not choices or rng.random() < .35):
            at = rows[0]
            del copy_[at][rng.randrange(len(copy_[at]))]
        elif choices:
            at = rng.choice(choices)
            copy_[at] = _mutate_text(copy_[at], rng)
        else:
            continue
        yield copy_


def _answer(function, signature, args):
    """The Python's answer to `args` (None when it raised or ran over CALL_LIMIT: nothing to compare), and its seconds."""
    started = time.perf_counter()
    signal.setitimer(signal.ITIMER_REAL, CALL_LIMIT)
    try:
        answer = python_call(function, signature, copy.deepcopy(args))
    except Exception:   # Slow included
        return None, 0
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
    return (copy.deepcopy(answer),), time.perf_counter() - started


def corpus(folder, modules, calls, skipped, mutate=0, seed=0):
    """The library's recorded inputs (`<module>.tsv`, a line is `<recorded answer> TAB <module>.variants TAB args`): decode each
    input for the installed Python's signature, answer it with that Python, keep the recorded answer out of it. A module that takes
    a `resolve` callback gets each input twice, with the symbol table the library recorded and with `resolve=None` (the form
    the app's passes without a symbol table send), and a few modules' lines end in a flag that says the table is present."""
    for path in sorted(Path(folder).expanduser().glob('*.tsv')):
        name = path.stem
        if name not in modules:
            continue
        module, function, signature = modules[name]
        parameters = list(signature.parameters.values())
        for line in path.read_text(encoding='utf-8').splitlines():
            parts = line.split('\t')
            if len(parts) < 3 or parts[1] != f'{name}.variants':
                continue
            fields = parts[2:]
            present = True
            if len(fields) == len(parameters) + 1 and fields[-1] in ('0', '1'):
                present = fields.pop() == '1'
            rest = parameters[len(fields):]
            if len(fields) > len(parameters) or any(p.default is inspect.Parameter.empty for p in rest):
                skipped.setdefault(name, 'corpus arity differs')
                continue
            try:
                args = [_rows(field) if p.name == 'rows' else _table(field) if p.name == 'resolve' else
                        _atom(field, p.name, None if p.default is inspect.Parameter.empty else p.default)
                        for field, p in zip(fields, parameters)] + [p.default for p in rest]
            except (ValueError, IndexError, OverflowError):
                skipped.setdefault(name, 'corpus input not decoded')
                continue
            forms = [args]
            for at, parameter in enumerate(parameters):
                if parameter.name == 'resolve' and args[at] is not None:
                    forms = [args, args[:at] + [None] + args[at + 1:]] if present else [args[:at] + [None] + args[at + 1:]]
            for form in forms:
                answer, seconds = _answer(function, signature, form)
                if answer is None:
                    continue
                calls[name].append(('corpus', form, answer[0], seconds))
                rng = random.Random(f'{seed}{name}{len(calls[name])}')
                for other in mutants(form, signature, mutate, rng):
                    result, seconds = _answer(function, signature, other)
                    if result is not None:
                        calls[name].append(('mutant', other, result[0], seconds))


def plain(value):
    return [plain(item) for item in value] if isinstance(value, (list, tuple)) else value


def judge(name, cases, options):
    """Replay `cases` on the Rust. Returns the report line and whether the module is routed (and on what evidence)."""
    from decomprepair import _rust_core
    fallbacks, answered, nonempty = collections.Counter(), collections.Counter(), collections.Counter()
    why = 'ok'
    rust_seconds = {}
    for kind, args, answer, _ in cases:
        started = time.perf_counter()
        got = _rust_core.call(f'{name}.variants', *args)
        rust_seconds[kind] = rust_seconds.get(kind, 0) + time.perf_counter() - started
        if got is NotImplemented:
            fallbacks[kind] += 1   # the Rust declines (a panic, an argument the wire cannot carry): the pass runs the Python
            continue
        if plain(got) != plain(answer):
            why = f'different answer ({kind})'
            break
        answered[kind] += 1
        nonempty[kind] += bool(answer)
    line = dict(calls=len(cases), declined=sum(fallbacks.values()), answered=dict(answered), nonempty=dict(nonempty),
                python_seconds={k: round(sum(c[3] for c in cases if c[0] == k), 4) for k in {c[0] for c in cases}},
                rust_seconds={k: round(v, 4) for k, v in rust_seconds.items()}, status=why)
    if why != 'ok':
        return line, None
    real = answered['pass'] + answered['sweep']
    if real >= options.minimum and (nonempty['pass'] + nonempty['sweep'] + nonempty['corpus'] or answered['pass'] >= options.minimum):
        return line, 'sample'
    synthetic = answered['corpus'] + answered['mutant']
    if synthetic >= options.corpus_minimum and nonempty['corpus'] + nonempty['mutant'] >= 3 and nonempty['corpus'] >= 1:
        return line, 'corpus'
    line['status'] = 'too few calls' if sum(answered.values()) else 'no twin'
    return line, None


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--home', default='~/Decomp-RetroReversing-dev')
    parser.add_argument('--functions', type=int, default=90)
    parser.add_argument('--per-project', type=int, default=6)
    parser.add_argument('--seed', type=int, default=0)
    parser.add_argument('--min-insns', type=int, default=15)
    parser.add_argument('--max-insns', type=int, default=250)
    parser.add_argument('--minimum', type=int, default=20)
    parser.add_argument('--corpus-minimum', type=int, default=20)
    parser.add_argument('--mutate', type=int, default=0, help='edited copies made of each corpus input (seeded by --seed)')
    parser.add_argument('--no-pass', action='store_true', help='skip the recorded draft pass (sweep and corpus only)')
    parser.add_argument('--sweep', action='store_true')
    parser.add_argument('--arches', default='mips')
    parser.add_argument('--corpus')
    parser.add_argument('--modules')
    parser.add_argument('--modules-file')
    parser.add_argument('--unrouted-only', action='store_true', help='sweep and corpus only the hand-wired modules not in the table')
    parser.add_argument('--shard')
    parser.add_argument('--results')
    parser.add_argument('--combine')
    parser.add_argument('--merge', action='store_true')
    parser.add_argument('--no-write', action='store_true')
    parser.add_argument('--report')
    options = parser.parse_args()
    sys.setrecursionlimit(10000)
    from decomprepair import _rust_core
    if not _rust_core.available():
        sys.exit('The Rust repair library is not installed: nothing to check.')
    results, functions = {}, []
    if options.combine:
        for part in options.combine.split(','):
            for name, entry in json.loads(Path(part).read_text(encoding='utf-8')).items():
                old = results.get(name)
                bad = lambda e: e is not None and e.get('status', '').startswith('different answer')   # noqa: E731
                if old is None or bad(entry) or (not bad(old) and (entry.get('route') or not old.get('route'))):
                    results[name] = entry
    else:
        functions = sample(options.home, options.functions, options.per_project, options.seed, options.min_insns, options.max_insns)
        modules = variants_modules()
        wanted = set(modules)
        if options.modules:
            wanted &= set(options.modules.split(','))
        if options.modules_file:
            wanted &= set(Path(options.modules_file).read_text(encoding='utf-8').split())
        if options.unrouted_only:
            current = json.loads(TABLE.read_text(encoding='utf-8')).get('twins', {}) if TABLE.exists() else {}
            wanted &= handwired() - set(current)
        if options.shard:
            index, count = (int(x) for x in options.shard.split('/'))
            wanted = {name for i, name in enumerate(sorted(wanted)) if i % count == index}
        calls, skipped = collections.defaultdict(list), {}
        if not options.no_pass:
            for name, cases in record(functions).items():
                if name in wanted:
                    calls[name].extend(cases)
        signal.signal(signal.SIGALRM, _alarm)
        pick = {name: modules[name] for name in wanted if name in modules}
        if options.sweep:
            sweep(functions, pick, options.arches.split(','), calls, skipped)
        if options.corpus:
            corpus(options.corpus, pick, calls, skipped, options.mutate, options.seed)
        for name in sorted(wanted):
            cases = calls.get(name, [])
            if not cases:
                results[name] = dict(calls=0, status=skipped.get(name, 'never called'))
                continue
            line, route = judge(name, cases, options)
            line['route'] = route
            if route:
                line['evidence'] = route
                line['sha256'] = hashlib.sha256(Path(modules[name][0].__file__).read_bytes()).hexdigest()
            results[name] = line
    if options.results:
        Path(options.results).write_text(json.dumps(results, indent=1, sort_keys=True), encoding='utf-8')
    twins = {}
    if options.merge and TABLE.exists():
        for name, entry in json.loads(TABLE.read_text(encoding='utf-8')).get('twins', {}).items():
            module = sys.modules.get('decomprepair.' + name) or __import__('decomprepair.' + name, fromlist=['x'])
            if hashlib.sha256(Path(module.__file__).read_bytes()).hexdigest() == entry.get('sha256'):
                twins[name] = entry   # a twin whose Python file changed is dropped until it is checked again
    for name, line in results.items():
        if line.get('route'):
            digest = line.get('sha256')
            twins[name] = dict(sha256=digest, route=True, **({'evidence': line['evidence']} if line['evidence'] != 'sample' else {}))
        elif line.get('status', '').startswith('different answer'):
            twins.pop(name, None)   # a twin that now differs is not routed, however it was listed before
    note = ('decomp-repair twins whose Rust answer equalled the Python one on every recorded call: a sample of open functions '
            '(the draft pass and a direct sweep of each module) or, where `evidence` says corpus, the library\'s recorded inputs and '
            'seeded edits of them; every one is routed to Rust. tools/verify_rust_twins.py makes this file.')
    if not options.no_write:
        TABLE.write_text(json.dumps(dict(note=note, twins=twins), indent=1, sort_keys=True) + '\n', encoding='utf-8')
    if options.report:
        Path(options.report).write_text(json.dumps(results, indent=1, sort_keys=True), encoding='utf-8')
    print(f'{len(twins)} twins, {sum(t["route"] for t in twins.values())} routed: {TABLE}')


if __name__ == '__main__':
    main()
