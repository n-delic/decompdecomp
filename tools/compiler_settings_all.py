#!/usr/bin/env python3
"""Run "Find better compiler settings" on every project, one after another (or --parallel N at once), resuming after
app restarts.

By default each project tests only the compiler profiles its own functions already use (the panel's "Only profiles
used in this project") and applies exact matches by itself; settings that only score better are left for you to
review in the panel. --all-profiles tests every installed compiler, --flags-only only flag variations, --retest
compares functions again that have an up-to-date comparison, and --apply-better also applies settings that only
score better.

Progress is stored in HOME/.decomp/compiler-settings-batch.json; a completed run starts again next time. A project
that fails goes to the end of the queue for one more try, then is skipped for this pass. Project-mode games are
passed over: the comparison is ROM-mode only. Only one batch runs per progress file. Ctrl-C stops the comparisons
this script started; completed results are saved and the next run resumes them.
"""
import argparse
import sys
import threading
import time
from pathlib import Path

from autopilot_all import one_at_a_time, timing
from project_batch import App, Reconnected, default_home, queue, save

PRINT_EVERY = 30  # seconds between progress lines for one project
NOT_ROM = 'needs a ROM-mode project'  # the app's refusal for a project-mode game
TOTALS = ('tried', 'confirmed', 'applied_count', 'improved')


def _count(value):
    return f'{value or 0:,}'


def describe(result):
    parts = [f"{_count(result.get('tried'))} functions tested", f"{_count(result.get('confirmed'))} exact matches",
             f"{_count(result.get('applied_count'))} applied"]
    if result.get('improved'):
        parts.append(f"{_count(result['improved'])} better but not matching (left for review)")
    return ', '.join(parts)


def _progress(progress):
    if not progress:
        return ''
    if progress.get('total') is None:
        return progress.get('stage') or ''
    return (f"{_count(progress.get('completed'))}/{_count(progress.get('total'))} functions, "
            f"{_count(progress.get('exact'))} exact, {_count(progress.get('applied_count'))} applied")


def run_project(app, slug, options, interval=5, *, label='', stop=None):
    """One project's comparison until it ends: its result, with `improved` (how many have better settings). None for
    a project-mode game, which the comparison doesn't take."""
    job = None
    try:
        while True:
            try:
                if job is None:
                    try:
                        job = app.request('/api/compilermap', {'slug': slug, 'all_installed': True, **options})['job']
                    except Reconnected:  # it may have started it: look before asking again
                        job = app.read(f'/api/compilermap?slug={slug}&view=comparison').get('job')
                        if job is None:
                            continue
                printed, last = 0.0, None
                while True:
                    status = app.request(f'/api/job?id={job}&log=0')
                    state = status.get('state')
                    if state == 'done':
                        result = status.get('result') or {}
                        result = {**result, 'improved': len(result.get('improvements') or ())}
                        print(f'{label}  finished: {describe(result)}', flush=True)
                        return result
                    if state == 'cancelled':
                        raise RuntimeError('the comparison was stopped in the app')
                    if state == 'error':
                        raise RuntimeError(status.get('error') or 'the comparison failed')
                    line = _progress(status.get('progress'))
                    if line and line != last and time.monotonic() - printed >= PRINT_EVERY:
                        print(f'{label}  {line}', flush=True)
                        last, printed = line, time.monotonic()
                    if stop is None:
                        time.sleep(interval)
                    elif stop.wait(interval):
                        raise KeyboardInterrupt
            except Reconnected:
                job = None  # a restarted app lost the job; a new one resumes from the saved comparisons
            except RuntimeError as error:
                if NOT_ROM in str(error):
                    print(f'{label}  passed over: a project-mode game (the comparison is ROM-mode only)', flush=True)
                    return None
                raise
    except KeyboardInterrupt:
        if job is not None:
            try:
                app.request('/api/job/cancel', {'id': job})
                print(f'\n{label or slug + ":"} stopping its comparison; completed results are saved.', file=sys.stderr)
            except (OSError, RuntimeError, Reconnected):
                print(f'\n{label or slug + ":"} could not confirm the stop; stop it in the app.', file=sys.stderr)
        raise


def failed(path, state, slug, error):
    """To the end of the queue for one more try, then skipped for this pass."""
    state['remaining'].remove(slug)
    retried = state.setdefault('retried', [])
    if slug in retried:
        retried.remove(slug)
        state.setdefault('skipped', {})[slug] = str(error)
        outcome = 'skipped for this pass'
    else:
        retried.append(slug)
        state['remaining'].append(slug)
        outcome = 'will try again after the others'
    save(path, state)
    return outcome


def done(path, state, slug, result):
    state['remaining'].remove(slug)
    if slug in state.get('retried', ()):
        state['retried'].remove(slug)
    totals = state.setdefault('totals', {'projects': 0})
    if result is None:
        totals['passed_over'] = totals.get('passed_over', 0) + 1
    else:
        totals['projects'] = totals.get('projects', 0) + 1
        for key in TOTALS:
            if isinstance(result.get(key), int):
                totals[key] = totals.get(key, 0) + result[key]
    save(path, state)


def summary(state):
    totals = state.get('totals') or {}
    if not totals.get('projects'):
        return None
    line = f"Totals for {_count(totals['projects'])} project{'s' if totals['projects'] != 1 else ''}: {describe(totals)}."
    if totals.get('passed_over'):
        line += f" {_count(totals['passed_over'])} project-mode games passed over."
    return line


def run_all(home, path, state, count, options, *, make_app=None, interval=5):
    """Up to `count` projects at once, each with its own connection."""
    make_app = make_app or (lambda: App(home))
    lock, stop = threading.Lock(), threading.Event()
    running = []

    def work(slug):
        try:
            result = run_project(make_app(), slug, options, interval, label=f'{slug}:', stop=stop)
        except KeyboardInterrupt:
            return
        except (OSError, ValueError, KeyError, RuntimeError) as error:
            with lock:
                outcome = failed(path, state, slug, error)
            print(f'{slug}: stopped: {error} ({outcome})', file=sys.stderr, flush=True)
            return
        with lock:
            done(path, state, slug, result)
            left = len(state['remaining'])
        print(f'{slug}: done; {left} projects remaining', flush=True)

    try:
        while True:
            running = [t for t in running if t.is_alive()]
            with lock:
                busy = {t.name for t in running}
                waiting = [slug for slug in state['remaining'] if slug not in busy]
                left = len(state['remaining'])
            while waiting and len(running) < count:
                slug = waiting.pop(0)
                print(f'{slug}: starting; {left} projects remaining', flush=True)
                thread = threading.Thread(target=work, args=(slug,), name=slug, daemon=True)
                thread.start()
                running.append(thread)
            if not running:
                return
            running[0].join(0.5)
    except KeyboardInterrupt:
        stop.set()
        for thread in running:
            thread.join()
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--home', type=Path, help="the app's data home (default: DECOMP_HOME, else the running app's)")
    parser.add_argument('--project', action='append', metavar='SLUG')
    parser.add_argument('--progress-file', type=Path)
    parser.add_argument('--parallel', type=int, default=1, metavar='N', help='projects to compare at once (default 1)')
    parser.add_argument('--all-profiles', action='store_true',
                        help='test every installed compiler, not only the profiles the project uses')
    parser.add_argument('--flags-only', action='store_true', help="keep each function's compiler, test its flags")
    parser.add_argument('--retest', action='store_true', help='compare again functions with an up-to-date comparison')
    parser.add_argument('--apply-better', action='store_true',
                        help='also apply settings that only score better (by default only exact matches are applied)')
    args = parser.parse_args()
    if args.parallel < 1:
        parser.error('--parallel needs at least 1')
    options = {'used_profiles_only': not args.all_profiles, 'flags_only': args.flags_only,
               'untested_only': not args.retest, 'apply_matches': True, 'auto_apply': args.apply_better}
    app = App(args.home or default_home())
    path = args.progress_file or app.home / '.decomp' / 'compiler-settings-batch.json'
    lock = one_at_a_time(path)
    if lock is None:
        print(f'Another compiler settings batch is already running with {path}; this one exits.', file=sys.stderr)
        return 0
    state, began = None, time.monotonic()
    try:
        state = queue(path, app.read('/api/projects?brief=1'), args.project)
        run_all(app.home, path, state, args.parallel, options)
        print('All projects completed. The next run starts from the first project.')
        if line := summary(state):
            print(line)
        timing(path, state, began)
        for slug, error in (state.get('skipped') or {}).items():
            print(f'  skipped after failing twice: {slug}: {error}', file=sys.stderr)
        return 0
    except KeyboardInterrupt:
        status = 130
    except (OSError, ValueError, KeyError, RuntimeError) as error:
        print(f'Compiler settings batch stopped: {error}. Progress is saved in {path}.', file=sys.stderr)
        status = 1
    finally:
        lock.close()
    if state is not None:
        if line := summary(state):
            print(f'So far this pass. {line}', file=sys.stderr)
        timing(path, state, began, out=sys.stderr)
    return status


if __name__ == '__main__':
    sys.exit(main())
