"""How many functions get a native judge plan, and do the native judge and the app's judge agree?

Run it on a SCRATCH COPY of a project home (AGENTS.md, "Never disturb the user's own decompdecomp": a copy of the databases made with
`sqlite3 "file:...?mode=ro" ".backup ..."`, the project folders copied, `projects.root` and every folder setting pointed at the copy).
It refuses to run on a home that is not under a temporary folder, and never writes anywhere but that home.

    DECOMP_HOME=/tmp/scratch-home DECOMP_WINDOW=0 DECOMP_TRAY=0 uv run python tools/native_judge_coverage.py survey
    DECOMP_HOME=/tmp/scratch-home ... tools/native_judge_coverage.py diff 60 [seed]     (needs a built gateway: cd gateway && cargo build --release)

`survey`: for every open function, `deep_judge_plan.prepare_explained`: counts by the reason the app's judge keeps a function.
`diff`: for a seeded sample of functions with a plan, the saved C and cheap rewrites of it are scored by `decomp-mcp-gateway
deep-judge-score` alone and by the app's compile -> link -> diff; any score that differs is printed as DISAGREE and the exit code is 1.
"""
import collections
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HOME = Path(os.environ.get('DECOMP_HOME', '')).resolve() if os.environ.get('DECOMP_HOME') else None
ROOT = Path(__file__).resolve().parent.parent


def _scratch_home():
    if HOME is None or not (HOME / '.decomp' / 'decomp.db').is_file():
        sys.exit('set DECOMP_HOME to a scratch copy of a home (it has no .decomp/decomp.db here)')
    temporary = {Path(tempfile.gettempdir()).resolve(), Path('/tmp').resolve(), Path('/private/tmp').resolve(), Path('/var/folders').resolve()}
    if not any(parent in temporary for parent in HOME.parents):
        sys.exit(f'{HOME} is not under a temporary folder: run this on a scratch COPY, never on a real home')
    return HOME


def _net():
    from decompnet.app.engine import RomNetwork
    home = _scratch_home()
    return RomNetwork(home / '.decomp' / 'decomp.db', home, project_databases=True)


def _open_functions(net, proj):
    store = net.project_store(proj['id'])
    return [row['name'] for row in store.all("SELECT name FROM functions WHERE status='open' ORDER BY id")]


def survey():
    from decompnet.app import deep_judge_plan
    net = _net()
    total = collections.Counter()
    for proj in net.store.all('SELECT id, slug FROM projects'):
        counts = collections.Counter()
        for name in _open_functions(net, proj):
            try:
                result, why = deep_judge_plan.prepare_explained(net, proj['slug'], name)
            except Exception as error:  # noqa: BLE001 - a survey says what broke, it does not stop at it
                result, why = None, f'error: {type(error).__name__}: {str(error)[:80]}'
            if result is not None:
                shutil.rmtree(result[1], ignore_errors=True)
            counts[why or 'plan'] += 1
        print(proj['slug'], dict(counts))
        total.update(counts)
    print('TOTAL', sum(total.values()))
    for reason, count in total.most_common():
        print(f'  {count:6d}  {reason}')


def _app_score(net, slug, name, source):
    from decompnet import scoring
    proj, fn = net.project_row(slug), net._function(name, slug)
    result = net._compile(proj, net._context(proj['id'], fn['unit'])['header'], source, fn)
    if not result.ok:
        return None
    candidate, verdict, _ = net._evaluate(fn, proj, result.obj)
    if candidate is None:
        return None
    return 0 if verdict else max(1, scoring.diff(net._target_obj(fn, proj), candidate).score)


def _candidates(source):
    """The saved C and the cheap rewrites of the kind a search sends: small edits that move the score, and ones that cannot compile."""
    yield 'saved', source
    yield 'plus-zero', source.replace('return', 'return 0 +', 1)
    yield 'newline', source.replace(';', ';\n    ', 1)
    yield 'unsigned', source.replace('int ', 'unsigned int ', 1)
    yield 'broken', 'int broken( {'
    yield 'asm', source + '\n__asm__("nop");\n'
    lines = source.split('\n')
    body = [i for i, line in enumerate(lines) if line.rstrip().endswith(';') and not line.lstrip().startswith(('for', 'if', 'while'))]
    if len(body) >= 2:
        swapped = list(lines)
        swapped[body[0]], swapped[body[1]] = swapped[body[1]], swapped[body[0]]
        yield 'swap', '\n'.join(swapped)
    if body:
        yield 'drop', '\n'.join(line for i, line in enumerate(lines) if i != body[-1])
    yield 'literal', re.sub(r'\b(\d+)\b', lambda m: str(int(m.group(1)) + 1), source, count=1)
    yield 'local', source.replace('{', '{\n    int unused_local;', 1)


def diff(per_project=30, seed=1):
    from decompnet.app import deep_judge_plan
    gateway = ROOT / 'gateway' / 'target' / 'release' / 'decomp-mcp-gateway'
    if not gateway.is_file():
        sys.exit('build the gateway first: cd gateway && cargo build --release')
    net, rng = _net(), random.Random(seed)
    tally, why_declined, disagreements = collections.Counter(), collections.Counter(), []
    for proj in net.store.all('SELECT id, slug FROM projects'):
        slug, names = proj['slug'], _open_functions(net, proj)
        rng.shuffle(names)
        done = 0
        for name in names:
            if done >= per_project:
                break
            prepared = deep_judge_plan.prepare(net, slug, name)
            if prepared is None:
                tally['no plan'] += 1
                continue
            plan_path, stage = prepared
            source = dict(net._function(name, slug)).get('best_source') or ''
            if len(source) < 12:
                shutil.rmtree(stage, ignore_errors=True)
                continue
            process = subprocess.Popen([str(gateway), 'deep-judge-score', '--judge-plan', plan_path], stdin=subprocess.PIPE,
                                       stdout=subprocess.PIPE, text=True, bufsize=1)
            try:
                for kind, candidate in _candidates(source):
                    process.stdin.write(json.dumps({'source': candidate}) + '\n')
                    process.stdin.flush()
                    answer, expected = json.loads(process.stdout.readline()), _app_score(net, slug, name, candidate)
                    if answer['result'] == 'scored':
                        agree = answer['score'] == expected and answer['exact'] == (expected == 0)
                        tally['scored, equal' if agree else 'DISAGREE'] += 1
                    elif answer['result'] in ('rejected', 'failed'):
                        agree = expected is None
                        tally['no score, equal' if agree else 'DISAGREE'] += 1
                    else:
                        agree = True
                        tally['declined (the app judges it)'] += 1
                        why_declined[re.sub(r'[0-9a-fA-F]{6,}', 'N', str(answer.get('why')))[:90]] += 1
                    if not agree:
                        disagreements.append((slug, name, kind, answer, expected))
                        print('DISAGREE', slug, name, kind, answer, 'app:', expected, flush=True)
            finally:
                process.stdin.close()
                process.wait(timeout=30)
                shutil.rmtree(stage, ignore_errors=True)
            done += 1
            tally['functions'] += 1
    print(dict(tally))
    print('declined because:', dict(why_declined))
    sys.exit(1 if disagreements else 0)


if __name__ == '__main__':
    command = sys.argv[1] if len(sys.argv) > 1 else ''
    if command == 'survey':
        survey()
    elif command == 'diff':
        diff(int(sys.argv[2]) if len(sys.argv) > 2 else 30, int(sys.argv[3]) if len(sys.argv) > 3 else 1)
    else:
        sys.exit(__doc__)
