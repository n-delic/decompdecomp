#!/usr/bin/env python3
"""Parity benchmark: the Python deep search against the Rust `deep-permute` search, over many real functions.

Comparisons on a handful of demo functions found a search that stalled on report order and a frontier that lost the one detour
a function needed, both by luck. This runs both searches on a stable sample of a project's open functions, each on a fresh
copy of the project database, and says where Rust does worse than Python, how often its runs disagree with each other, and
which repair families Python's winning runs used.

It never touches a live home. `prepare` takes a READ-ONLY backup of one project (`sqlite3 file:...?mode=ro` .backup, the folder
cloned) into a scratch base; every run then clones that base again, repoints the clone's project folder at itself and drops
the clone's folder-owner record, so nothing a search writes can reach the original (app/folder_owner.py).

    python tools/deep_search_parity.py prepare --home ~/Decomp-RetroReversing-dev --slug <slug> --base /tmp/base
    python tools/deep_search_parity.py select  --base /tmp/base --slug <slug> --count 120 --out /tmp/out/sample.json
    python tools/deep_search_parity.py bench   --base /tmp/base --slug <slug> --sample /tmp/out/sample.json --out /tmp/out \\
        --gateway gateway/target/release/decomp-mcp-gateway --engine-lib <libdecomprepair_core>
    python tools/deep_search_parity.py report  --out /tmp/out

The outputs name functions and project kinds: keep them out of the repository."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import statistics
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCORE_BUCKETS = (20, 60, 150, 400)  # upper bounds of the starting-score strata; one more stratum above the last
SIZE_BUCKETS = (100, 200, 400)  # bytes: the strata of function size


# ---- pure parts (tested in tests/test_deep_search_parity.py) -----------------------------------------------------------------

def bucket(value, bounds):
    """Index of the first bound `value` does not exceed, or len(bounds) when it exceeds all of them."""
    for index, bound in enumerate(bounds):
        if value <= bound:
            return index
    return len(bounds)


def stable_key(seed, name):
    return hashlib.sha1(f'{seed}:{name}'.encode()).hexdigest()


def stratified_sample(rows, count, seed=0):
    """`count` rows spread over (starting score, size) strata: round-robin over the strata, each in a seeded stable order, so the
    same project and seed always select the same functions and no stratum is starved by a bigger one. Rows: dicts with `name`,
    `size`, `best_score`."""
    strata = {}
    for row in rows:
        strata.setdefault((bucket(row['best_score'], SCORE_BUCKETS), bucket(row['size'], SIZE_BUCKETS)), []).append(row)
    queues = [sorted(group, key=lambda r: stable_key(seed, r['name'])) for _, group in sorted(strata.items())]
    chosen = []
    while queues and len(chosen) < count:
        for queue in queues:
            if queue and len(chosen) < count:
                chosen.append(queue.pop(0))
        queues = [queue for queue in queues if queue]
    return chosen


def outcome(run):
    """(matched, best score, candidates tried) of one run record; an errored run counts what the database held after it (nothing
    when that could not be read)."""
    if not run:
        return False, None, 0
    if run.get('error'):  # an error after the search ended (a late sync) still left the database's answer
        after = run.get('state_after_error') or {}
        return after.get('status') == 'matched', after.get('best_score'), 0
    return bool(run.get('matched')), run.get('best_score'), int(run.get('tested') or 0)


def rank(run):
    """A sortable quality for a run: matched beats any score, a lower score beats a higher one, no score is last."""
    matched, best, _ = outcome(run)
    if matched:
        return (0, 0)
    return (1, best if best is not None else 10 ** 12)


def classify(python, rust_runs):
    """How the Rust runs compare with the Python run for one function: better, equal, worse (the WORST Rust run is what counts, so a
    nondeterministic search that sometimes misses is `worse` and one that only sometimes beats Python is `equal`), plus whether the
    Rust runs disagree with each other."""
    if not rust_runs:
        return {'verdict': 'no-rust-run', 'nondeterministic': False}
    ranks = [rank(run) for run in rust_runs]
    py = rank(python)
    worst, best = max(ranks), min(ranks)
    if worst > py:
        verdict = 'worse'
    elif worst < py:
        verdict = 'better'  # every Rust run beat Python: one that only sometimes does is `equal` and `nondeterministic`
    else:
        verdict = 'equal'
    return {'verdict': verdict, 'nondeterministic': len(set(ranks)) > 1, 'python': py, 'rust_worst': worst, 'rust_best': best}


def fell_back(run):
    """Whether a run that was meant to use Rust was searched by Python (its log says which engine searched)."""
    lines = [line for line in (run or {}).get('log', []) if line.startswith('Search engine:')]
    return bool(lines) and lines[-1].startswith('Search engine: Python') or any('searching in Python' in line for line in (run or {}).get('log', []))


JUDGE_LINE = re.compile(r'deep judge: native (\d+) judged here, (\d+) rejected by the source check, (\d+) did not compile, (\d+) judged by the app')


def judge_share(log_text):
    """{'native', 'app', 'did_not_compile'} from the gateway's last `deep judge: native N judged here ...` line (its own account of
    which judge scored the run's candidates), or None when it printed none."""
    found = JUDGE_LINE.findall(log_text or '')
    if not found:
        return None
    native, rejected, failed, app = (int(value) for value in found[-1])
    return {'native': native, 'app': app, 'did_not_compile': failed, 'rejected': rejected}


CRASH = re.compile(r'dyld|Library not loaded|Traceback|panicked|could not start', re.I)
DELEGATED = re.compile(r"deep judge: delegated to the app's judge: (.+)")


def delegated_reasons(log_text):
    """{reason: count} of the gateway's `delegated to the app's judge: <why>` lines (which candidates its native judge declined, and why)."""
    counts = {}
    for reason in DELEGATED.findall(log_text or ''):
        counts[reason.strip()] = counts.get(reason.strip(), 0) + 1
    return counts


def families_that_won(run):
    """The repair families a run's own records credit with an improvement or a match."""
    return sorted({row['family'] for row in (run or {}).get('families', []) if row.get('improved') or row.get('matched')})


def summarise(functions):
    """The numbers of the report from {name: {size, start, python: run, rust: [run, ...]}}."""
    verdicts, names = {}, {}
    py_matched = rust_matched_any = rust_matched_all = 0
    py_walls, rust_walls, py_tested, rust_tested = [], [], [], []
    nondeterministic = fallbacks = rust_runs_total = 0
    missed = {}
    native = app = 0
    mostly_app = []
    for name, entry in functions.items():
        python, rust = entry.get('python'), entry.get('rust', [])
        verdict = classify(python, rust)
        verdicts[name] = verdict
        names.setdefault(verdict['verdict'], []).append(name)
        py_matched += outcome(python)[0]
        if rust:
            rust_matched_any += any(outcome(run)[0] for run in rust)
            rust_matched_all += all(outcome(run)[0] for run in rust)
        nondeterministic += verdict['nondeterministic']
        if python and not python.get('error'):
            py_walls.append(python['wall'])
            py_tested.append(outcome(python)[2])
        for run in rust:
            rust_runs_total += 1
            share = run.get('judge') or {}
            native += share.get('native', 0)
            app += share.get('app', 0)
            fallbacks += fell_back(run)
            if not run.get('error'):
                rust_walls.append(run['wall'])
                rust_tested.append(outcome(run)[2])
        shares = [run.get('judge') for run in rust if run.get('judge')]
        if shares and sum(x['native'] for x in shares) < 0.1 * max(1, sum(x['native'] + x['app'] for x in shares)):
            mostly_app.append(name)
        if verdict['verdict'] == 'worse':
            for family in families_that_won(python):
                missed[family] = missed.get(family, 0) + 1
    count = len(functions)
    py_rate = (sum(py_tested) / sum(py_walls)) if py_walls and sum(py_walls) else None
    rust_rate = (sum(rust_tested) / sum(rust_walls)) if rust_walls and sum(rust_walls) else None
    return {
        'functions': count,
        'python_matched': py_matched,
        'rust_matched_in_any_run': rust_matched_any,
        'rust_matched_in_every_run': rust_matched_all,
        'verdicts': {kind: len(items) for kind, items in sorted(names.items())},
        'worse': sorted(names.get('worse', [])),
        'nondeterministic': nondeterministic,
        'rust_runs': rust_runs_total,
        'rust_fallbacks_to_python': fallbacks,
        'median_wall_python': statistics.median(py_walls) if py_walls else None,
        'median_wall_rust': statistics.median(rust_walls) if rust_walls else None,
        'candidates_per_second_python': py_rate,
        'candidates_per_second_rust': rust_rate,
        'candidates_judged_natively': native,
        'candidates_judged_by_the_app': app,
        'functions_judged_mostly_by_the_app': sorted(mostly_app),
        'families_python_won_where_rust_is_worse': dict(sorted(missed.items(), key=lambda item: (-item[1], item[0]))),
    }


def markdown(summary, functions, skipped=None):
    """A short readable report of `summarise`'s numbers; the worse cases are listed by size and starting score, not by title."""
    count = max(1, summary['functions'])
    lines = ['# Deep search parity: Rust against Python', '',
             f"Functions: {summary['functions']}. Rust runs: {summary['rust_runs']}"
             + (f"; skipped (the native judge cannot take them): {skipped}" if skipped is not None else ''), '',
             '| | Python | Rust (any run) | Rust (every run) |', '|---|---|---|---|',
             f"| matched | {summary['python_matched']} | {summary['rust_matched_in_any_run']} | {summary['rust_matched_in_every_run']} |",
             '', 'Verdict of the WORST Rust run against the Python run: '
             + ', '.join(f'{kind} {number} ({100 * number / count:.0f}%)' for kind, number in summary['verdicts'].items()) + '.',
             f"Rust runs that disagree with each other (same function, same budget): {summary['nondeterministic']} of "
             f"{summary['functions']} functions. Fell back to the Python search: {summary['rust_fallbacks_to_python']} of "
             f"{summary['rust_runs']} runs.", '']
    if summary['median_wall_python'] and summary['median_wall_rust']:
        lines.append(f"Median wall time: Python {summary['median_wall_python']:.1f} s, Rust {summary['median_wall_rust']:.1f} s; "
                     f"candidates per second: Python {summary['candidates_per_second_python'] or 0:.1f}, "
                     f"Rust {summary['candidates_per_second_rust'] or 0:.1f}.")
        lines.append('')
    if summary['candidates_judged_natively'] + summary['candidates_judged_by_the_app']:
        total = summary['candidates_judged_natively'] + summary['candidates_judged_by_the_app']
        lines.append(f"Judging in the Rust runs: {summary['candidates_judged_natively']} of {total} candidates ({100 * summary['candidates_judged_natively'] / total:.0f}%) "
                     f"were judged natively; {len(summary['functions_judged_mostly_by_the_app'])} functions were judged mostly (over 90%) by the app's Python judge.")
        lines.append('')
    if summary['worse']:
        lines += ['## Where Rust is worse', '', '| function | size (bytes) | start | Python | Rust runs |', '|---|---|---|---|---|']
        for name in summary['worse']:
            entry = functions[name]
            def show(run):
                matched, best, tested = outcome(run)
                return 'matched' if matched else f'{best} ({tested})'
            lines.append(f"| {name} | {entry.get('size')} | {entry.get('start')} | {show(entry.get('python'))} | "
                         + ', '.join(show(run) for run in entry.get('rust', [])) + ' |')
        lines.append('')
    if summary['families_python_won_where_rust_is_worse']:
        lines += ['## Families Python credited where Rust is worse (functions)', '']
        lines += [f'- {family}: {number}' for family, number in summary['families_python_won_where_rust_is_worse'].items()]
        lines.append('')
    return '\n'.join(lines) + '\n'


# ---- running (not unit tested: they need a project and the toolchains) ------------------------------------------------------

def clone(source: Path, target: Path):
    """A copy-on-write clone where the filesystem has them (APFS `cp -c`), else a plain copy."""
    target.parent.mkdir(parents=True, exist_ok=True)
    if sys.platform == 'darwin':
        if subprocess.run(['cp', '-c', '-R', str(source), str(target)], check=False, capture_output=True).returncode == 0:
            return
        shutil.rmtree(target, ignore_errors=True)
    if source.is_dir():
        shutil.copytree(source, target)
    else:
        shutil.copy2(source, target)


def prepare(home: Path, slug: str, base: Path):
    """Back one project of `home` up into `base`, read-only on the original, pointed at itself."""
    import sqlite3
    main = home / '.decomp' / 'decomp.db'
    if not main.is_file():
        raise SystemExit(f'{main} is not a decompdecomp home')
    if base.exists():
        raise SystemExit(f'{base} exists: remove it first')
    (base / '.decomp' / 'project-databases').mkdir(parents=True)

    def backup(source: Path, target: Path):
        reader = sqlite3.connect(f'file:{source}?mode=ro', uri=True)
        try:
            writer = sqlite3.connect(target)
            try:
                reader.backup(writer)
            finally:
                writer.close()
        finally:
            reader.close()

    backup(main, base / '.decomp' / 'decomp.db')
    sys.path.insert(0, str(ROOT / 'src'))
    from decompnet.store import Store
    catalog = Store(base / '.decomp' / 'decomp.db')
    row = catalog.one('SELECT id FROM projects WHERE slug=?', slug)
    if row is None:
        raise SystemExit(f'no project {slug!r} in {main}')
    pid = row['id']
    for suffix in ('', '.transcripts.sqlite3'):
        source = home / '.decomp' / 'project-databases' / f'{pid}.sqlite3{suffix}'
        if source.is_file():
            backup(source, base / '.decomp' / 'project-databases' / f'{pid}.sqlite3{suffix}')
    catalog._migration_admin = True  # (the catalog's triggers refuse edits to projects that moved to their own database)
    with catalog.tx() as db:
        db.execute('DELETE FROM projects WHERE id<>?', (pid,))  # the other projects' databases are not copied
        db.execute('UPDATE projects SET root=? WHERE id=?', (str(base / slug), pid))
    clone(home / slug, base / slug)
    print(f'prepared {slug} (project {pid}) in {base}')


def open_net(base_or_run: Path, slug: str):
    sys.path.insert(0, str(ROOT / 'src'))
    from decompnet.app.engine import RomNetwork
    return RomNetwork(base_or_run / '.decomp' / 'decomp.db', base_or_run, project_databases=True)


def open_copy(base: Path, run_dir: Path, slug: str):
    """A fresh clone of the base in `run_dir`, repointed at itself, opened. The clone's project folder, root and settings name
    only itself, so nothing a search writes can reach the base or the home it came from."""
    shutil.rmtree(run_dir, ignore_errors=True)
    databases = base / '.decomp' / 'project-databases'
    clone(base / '.decomp' / 'decomp.db', run_dir / '.decomp' / 'decomp.db')
    for path in sorted(databases.iterdir()):
        if path.name.endswith('.sqlite3'):
            clone(path, run_dir / '.decomp' / 'project-databases' / path.name)
    clone(base / slug, run_dir / slug)
    # Repoint the clone at itself BEFORE anything syncs it: a sync of a project that still names another home's (or the base's)
    # folders is refused (app/folder_owner.py), and `project_row(sync=False)` reads the row without one.
    net = open_net(run_dir, slug)
    proj = net.project_row(slug, sync=False)
    store = net.project_store(proj['id'])
    store._migration_admin = True
    net.store._migration_admin = True
    with store.tx() as db:
        cfg = json.loads(db.execute('SELECT config FROM projects WHERE id=?', (proj['id'],)).fetchone()['config'])
        cfg.pop('folder_owner', None)
        cfg['auto_commit_matches'] = False
        cfg['auto_push'] = False
        db.execute('UPDATE projects SET root=?,config=? WHERE id=?', (str(run_dir / slug), json.dumps(cfg), proj['id']))
    if store is not net.store:
        with net.store.tx() as db:
            db.execute('UPDATE projects SET root=? WHERE id=?', (str(run_dir / slug), proj['id']))
    return net, store


def screen_and_select(base: Path, slug: str, count: int, seed: int, out: Path):
    """The stable stratified sample of open, scored functions the native judge can take; says how many it had to skip."""
    scratch = out.parent / 'screen-scratch'
    os.environ['DECOMP_HOME'] = str(scratch)  # nothing is written to a real home
    os.environ['DECOMP_WINDOW'] = os.environ['DECOMP_TRAY'] = '0'
    net, store = open_copy(base, scratch, slug)
    pid = net.project_row(slug, sync=False)['id']
    rows = [dict(row) for row in store.all(
        "SELECT name,size,best_score FROM functions WHERE project_id=? AND status='open' AND best_score IS NOT NULL "
        "AND size>=40 AND size<=1600 AND best_score>0", pid)]
    from decompnet.app import deep_judge_plan, deep_judge_worker
    pool = stratified_sample(rows, count * 6, seed)  # (a third or fewer of the saved C of an older project scores today)
    chosen, skipped = [], {'no native judge plan': 0, 'saved C does not score in the current context': 0}
    for row in pool:
        if len(chosen) >= count:
            break
        try:
            plan = deep_judge_plan.prepare(net, slug, row['name'])
        except Exception:  # noqa: BLE001 - a function the plan cannot be made for is one the native judge cannot take
            plan = None
        if plan is None:
            skipped['no native judge plan'] += 1
            continue
        shutil.rmtree(plan[1], ignore_errors=True)
        try:  # the saved C must score today (a stale symbol name leaves it unscorable, and the Python search refuses it too)
            judge = deep_judge_worker.NetJudge(net, slug, row['name'])
            scored = judge(net._function(row['name'], slug)['best_source'])
        except Exception:  # noqa: BLE001
            scored = {}
        if (scored or {}).get('score') is None and not (scored or {}).get('matched'):
            skipped['saved C does not score in the current context'] += 1
            continue
        chosen.append(row)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({'slug': slug, 'seed': seed, 'skipped': skipped, 'candidates': len(pool), 'functions': chosen}, indent=1))
    shutil.rmtree(scratch, ignore_errors=True)
    print(f'selected {len(chosen)} of {len(rows)} open scored functions; skipped: {skipped}')


class Log:
    """The search's log: its lines (and when each came, seconds since the run began) and a thin record of the progress updates, so a run's
    wall time can be split into the first moves before the child, the child's own search and what comes after (`time_breakdown`)."""

    def __init__(self):
        self.lines, self.timed, self.updates = [], [], []
        self.began = time.monotonic()
        self._last_update = None

    def __call__(self, line):
        self.lines.append(str(line))
        self.timed.append((round(time.monotonic() - self.began, 2), str(line)[:160]))

    def check_cancel(self):
        pass

    def progress(self, value):
        now = round(time.monotonic() - self.began, 2)
        kept = {key: value.get(key) for key in ('phase', 'tested', 'best_score', 'seconds_left', 'variant_limit', 'engine') if key in value}
        if kept and kept != self._last_update and (not self.updates or now - self.updates[-1][0] >= 2 or kept.get('phase') != self.updates[-1][1].get('phase')):
            self.updates.append((now, kept))
            self._last_update = kept


def time_breakdown(timed, wall):
    """Where a run's wall time went, from its timestamped log. `setup` is everything before the search's first line ('Searching ...'): the
    benchmark's own work (cloning the project and opening it), which no search budget covers. Then, for a Rust run, `first_moves` (the
    compiler sweeps, profile probe, baseline and draft passes before the child), `child` (the child's own search: its 'Search engine:
    Rust' line to its closing 'candidates tested by the Rust search' line) and `after` (the rest: recording, the result). `search` is
    wall minus setup: what a user who asked for N minutes actually waited for."""
    setup = next((t for t, line in timed if line.startswith('Searching ')), None)
    base = setup or 0.0
    out = {'setup': None if setup is None else round(setup, 1), 'search': round(wall - base, 1), 'wall': round(wall, 1)}
    started = next((t for t, line in timed if line.startswith('Search engine: Rust')), None)
    ended = next((t for t, line in reversed(timed) if 'candidates tested by the Rust search' in line), None)
    if started is None:
        return {**out, 'first_moves': None, 'child': None, 'after': None}
    ended = ended if ended is not None and ended >= started else None
    return {**out, 'first_moves': round(started - base, 1), 'child': None if ended is None else round(ended - started, 1),
            'after': None if ended is None else round(wall - ended, 1)}


def final_state(store, name):
    """The function's status and best score read straight from the project database: `net._function` syncs the progress folder first, and a
    project whose manifest the app's own validator rejects raises there after the search has finished."""
    row = store.one('SELECT status,best_score FROM functions WHERE name=?', name)
    return {'status': row['status'], 'best_score': row['best_score']} if row else {'status': None, 'best_score': None}


def run_one(args):
    """One search of one function on a fresh clone of the base, in this process (the orchestrator starts one process per run)."""
    base, run_dir = Path(args.base), Path(args.scratch)
    # Everything the app writes beside a search (logs, the object cache, compiler temp files) lives under DECOMP_HOME, which defaults
    # to the user's own home for a checkout: pin it to this run's scratch folder before anything imports the app.
    run_dir.mkdir(parents=True, exist_ok=True)
    os.environ['DECOMP_HOME'] = str(run_dir)
    os.environ['DECOMP_WINDOW'] = os.environ['DECOMP_TRAY'] = '0'
    result = {'function': args.function, 'mode': args.mode}
    started = time.monotonic()
    log = Log()
    try:
        net, store = open_copy(base, run_dir, args.slug)
        before = net._function(args.function, args.slug)
        result['start'] = before['best_score']
        from decompnet.app import deep_permuter
        found = deep_permuter.run(net, args.slug, args.function, args.minutes, args.variants, log, 1, 1, False, args.slots)
        after = final_state(store, args.function)
        result.update(matched=after['status'] == 'matched' or bool(found.get('matched')), best_score=after['best_score'],
                      tested=found.get('tested'), engine=found.get('engine'), reason=found.get('reason'))
        families = []
        for table, columns in (('repair_input_effects', 'family,improved,0 AS matched'),
                               ('deep_permutation_measurements', 'family,improved,matched')):
            try:
                families += [dict(row) for row in store.all(f'SELECT {columns} FROM {table} WHERE function_id=?', before['id'])]
            except Exception:  # noqa: BLE001 - a table this build lacks is just no evidence
                pass
        result['families'] = families
        totals = {}
        for table, mapping in (('deep_permutation_measurements', 'attempted,compile_failed,unscored,unchanged,worse,improved,matched'),
                               ('repair_input_effects', 'attempted,no_edit,same_output,worse,failed,improved')):
            try:
                row = store.one(f'SELECT {",".join(f"SUM({c}) AS {c}" for c in mapping.split(","))} FROM {table} WHERE function_id=?', before['id'])
                if row and row['attempted']:
                    totals[table] = {c: int(row[c] or 0) for c in mapping.split(',')}
            except Exception:  # noqa: BLE001 - a table this build lacks is just no evidence
                pass
        result['measure'] = totals
    except BaseException as error:  # noqa: BLE001 - one function's failure is a result, not the end of the benchmark
        try:
            result['state_after_error'] = final_state(store, args.function)
        except Exception:  # noqa: BLE001
            pass
        import traceback
        result['error'] = f'{type(error).__name__}: {str(error)[:300]}'
        result['trace'] = traceback.format_exc()[-2500:]
    result['wall'] = time.monotonic() - started
    gateway_log = os.environ.get('PARITY_GW_LOG')
    if gateway_log and Path(gateway_log).is_file():
        text = Path(gateway_log).read_text(errors='replace')
        result['judge'] = judge_share(text)
        result['delegated'] = delegated_reasons(text)
        result['crash_lines'] = [line[:160] for line in text.splitlines() if CRASH.search(line)][:5]
        result['not_remembered'] = sum(1 for line in text.splitlines() if 'were not remembered' in line or 'was not remembered' in line)
        result['not_remembered_why'] = sorted({line.split('remembered:')[-1].strip()[:100] for line in text.splitlines() if 'not remembered' in line})[:3]
        Path(gateway_log).unlink(missing_ok=True)
    result['log'] = log.lines[-40:]
    result['timeline'] = log.timed[-120:]
    result['updates'] = log.updates[-120:]
    result['breakdown'] = time_breakdown(log.timed, result['wall'])
    Path(args.out).write_text(json.dumps(result))
    keep = os.environ.get('PARITY_KEEP')
    if not (keep and (result.get('error') or keep == 'all')):  # (PARITY_KEEP=1 keeps a failed run's clone for a look; =all keeps every run's)
        shutil.rmtree(run_dir, ignore_errors=True)


def bench(args):
    sample = json.loads(Path(args.sample).read_text())
    out = Path(args.out)
    (out / 'runs').mkdir(parents=True, exist_ok=True)
    env_base = dict(os.environ, DECOMP_WINDOW='0', DECOMP_TRAY='0', DECOMPNET_TOOLCHAINS=args.toolchains, PYTHONPATH=str(ROOT / 'src'),
                    DECOMP_RUST_PREPASS=os.environ.get('DECOMP_RUST_PREPASS', ''), HOME=str(out / 'home'))
    if args.process_names:
        env_base.pop('DECOMP_PROCESS_NAMES', None)  # the app's own default (named children), to see whether they start
    else:
        env_base['DECOMP_PROCESS_NAMES'] = '0'  # (a named hard link of a uv-managed Python did not start before the fix)
    (out / 'home').mkdir(exist_ok=True)
    wrapper = out / 'gateway-wrapper.sh'  # the gateway's own stderr (which judge scored what) goes to a file per run
    wrapper.write_text('#!/bin/sh\nexec "$PARITY_GATEWAY" "$@" 2>>"$PARITY_GW_LOG"\n')
    wrapper.chmod(0o755)
    jobs = []
    arms = set(args.arms.split(','))
    for entry in sample['functions']:
        if 'python' in arms:
            jobs.append((entry['name'], 'python', 0))
        if 'rust' in arms:
            for index in range(args.rust_runs):
                jobs.append((entry['name'], 'rust', index))

    def go(job):
        name, mode, index = job
        result_file = out / 'runs' / f'{hashlib.sha1(name.encode()).hexdigest()[:12]}-{mode}-{index}.json'
        if result_file.exists():
            return
        env = dict(env_base)
        if mode == 'python':
            env['DECOMP_RUST_PERMUTER'] = 'off'
        else:
            env.update(DECOMP_RUST_PERMUTER='on', DECOMP_MCP_GATEWAY=str(wrapper), PARITY_GATEWAY=str(Path(args.gateway).resolve()),
                       PARITY_GW_LOG=str(out / 'scratch' / f'gw-{abs(hash(name)) % 10**8}-{index}.log'), DECOMP_REPAIR_ENGINE_LIB=args.engine_lib,
                       DECOMP_RUST_PERMUTER_WORKERS=str(args.slots), DECOMP_DEEP_JUDGE_TRACE='1')  # (the trace names why a candidate went to the app's judge)
            (out / 'scratch').mkdir(parents=True, exist_ok=True)
        command = ['nice', '-n', '10', sys.executable, str(Path(__file__).resolve()), 'run-one', '--base', args.base, '--slug', sample['slug'],
                   '--function', name, '--mode', mode, '--minutes', str(args.minutes), '--variants', str(args.variants),
                   '--slots', str(args.slots), '--scratch', str(out / 'scratch' / f'{mode}-{index}-{abs(hash(name)) % 10**8}'),
                   '--out', str(result_file)]
        subprocess.run(command, env=env, check=False, timeout=args.minutes * 60 * 3 + 600, capture_output=True)
        print(f'done {mode}#{index} {name}', flush=True)

    with ThreadPoolExecutor(max_workers=args.parallel) as pool:
        list(pool.map(go, jobs))


def collect(out: Path):
    sample = json.loads((out / 'sample.json').read_text()) if (out / 'sample.json').exists() else {'functions': []}
    sizes = {entry['name']: entry for entry in sample['functions']}
    functions = {}
    for path in sorted((out / 'runs').glob('*.json')):
        run = json.loads(path.read_text())
        entry = functions.setdefault(run['function'], {'python': None, 'rust': []})
        meta = sizes.get(run['function'], {})
        entry.setdefault('size', meta.get('size'))
        entry.setdefault('start', run.get('start', meta.get('best_score')))
        if run['mode'] == 'python':
            entry['python'] = run
        else:
            entry['rust'].append(run)
    return {name: entry for name, entry in functions.items() if entry['python'] is not None}, sample.get('skipped')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    sub = parser.add_subparsers(dest='command', required=True)
    p = sub.add_parser('prepare')
    p.add_argument('--home', required=True)
    p.add_argument('--slug', required=True)
    p.add_argument('--base', required=True)
    p = sub.add_parser('select')
    p.add_argument('--base', required=True)
    p.add_argument('--slug', required=True)
    p.add_argument('--count', type=int, default=120)
    p.add_argument('--seed', type=int, default=0)
    p.add_argument('--out', required=True)
    for name in ('bench', 'run-one'):
        p = sub.add_parser(name)
        p.add_argument('--base', required=True)
        p.add_argument('--minutes', type=int, default=1)
        p.add_argument('--variants', type=int, default=400)
        p.add_argument('--slots', type=int, default=2, help='compile slots of the Python search and workers of the Rust child')
        if name == 'bench':
            p.add_argument('--sample', required=True)
            p.add_argument('--out', required=True)
            p.add_argument('--gateway', required=True)
            p.add_argument('--engine-lib', required=True)
            p.add_argument('--toolchains', default=str(Path.home() / 'Library' / 'Application Support' / 'decompnet' / 'toolchains'))
            p.add_argument('--parallel', type=int, default=4)
            p.add_argument('--rust-runs', type=int, default=2)
            p.add_argument('--process-names', action='store_true', help="leave the app's process naming at its default instead of off")
            p.add_argument('--arms', default='python,rust', help='which searches to run: python, rust or both')
        else:
            p.add_argument('--slug', required=True)
            p.add_argument('--function', required=True)
            p.add_argument('--mode', choices=('python', 'rust'), required=True)
            p.add_argument('--scratch', required=True)
            p.add_argument('--out', required=True)
    p = sub.add_parser('report')
    p.add_argument('--out', required=True)
    args = parser.parse_args(argv)
    if args.command == 'prepare':
        os.environ['DECOMP_HOME'] = str(Path(args.base) / '.scratch-home')  # the app's own writes never reach a real home
        prepare(Path(args.home).expanduser(), args.slug, Path(args.base))
    elif args.command == 'select':
        screen_and_select(Path(args.base), args.slug, args.count, args.seed, Path(args.out))
    elif args.command == 'run-one':
        run_one(args)
    elif args.command == 'bench':
        bench(args)
    else:
        out = Path(args.out)
        functions, skipped = collect(out)
        summary = summarise(functions)
        (out / 'report.json').write_text(json.dumps({'summary': summary, 'functions': functions}, indent=1))
        (out / 'report.md').write_text(markdown(summary, functions, skipped))
        print(markdown(summary, functions, skipped))


if __name__ == '__main__':
    main()
