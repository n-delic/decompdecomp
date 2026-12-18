#!/usr/bin/env python3
"""Run Autopilot one project at a time, resuming after app restarts.

Progress is stored in HOME/.decomp/autopilot-batch.json. A completed run starts
again next time. Use --progress-file for independent project selections.
Ctrl-C requests cancellation of an Autopilot started by this script.
"""
import argparse
import sys
import time
from pathlib import Path

from cross_game_all import project_path
from project_batch import App, Reconnected, default_home, finish_project, queue

PRINT_EVERY = 30  # seconds between lines within one phase, so a long run over hundreds of projects stays readable


def read_status(app, slug):
    overview = app.request(project_path(slug))
    return overview.get('autopilot') or {}, overview.get('twins') or {}


def _count(value):
    return f'{value or 0:,}'


def describe(status, twins=None):
    """One line of what Autopilot is doing now, with the counter of its current phase.

    Only the drafts phase fills tried/total: the phases before it (preparing a fork's candidates, the twins pass) and
    after it (repairing saved C) keep their own counters, which printed as a frozen "0/0 tried".
    """
    twins = twins or {}
    phase = status.get('phase') or status.get('state') or 'starting'
    if status.get('paused_for_search'):
        return 'paused: waiting for a cross-game search to end'
    if phase == 'queued':
        return "queued: other games' Autopilots are running"
    if phase == 'preparing':
        current = status.get('candidate_current')
        return f"preparing: {_count(status.get('candidate_units'))} units prepared" + (f' ({current})' if current else '')
    if phase == 'twins':
        progress = twins.get('progress') or {}
        line = f"twins: {_count(twins.get('matched'))} matched from reused C"
        if progress.get('total'):
            line += f", {_count(progress.get('done'))}/{_count(progress['total'])} {progress.get('phase') or 'checked'}"
        elif progress.get('phase'):
            line += f", {progress['phase']}"
        return line
    if phase == 'repairs':
        return (f"repairs: {_count(status.get('repair_done'))}/{_count(status.get('repair_total'))} saved C checked, "
                f"{_count(status.get('repair_matched'))} matched")
    if phase == 'drafts':
        near = f", {_count(status['near'])} 90%+" if status.get('near') else ''
        return f"drafts: {_count(status.get('tried'))}/{_count(status.get('total'))} tried, {_count(status.get('matched'))} matched{near}"
    return f'{phase}: {finished(status)}'


def finished(status):
    parts = [f"{_count(status.get('matched'))} matched"]
    if status.get('twins'):
        parts.append(f"{_count(status['twins'])} from reused C")
    if status.get('tried'):
        parts.append(f"{_count(status['tried'])} drafts tried")
    if status.get('repair_done'):
        parts.append(f"{_count(status['repair_done'])} saved C repairs checked")
    return ', '.join(parts)


def run_project(app, slug, interval=5):
    owned = False
    try:
        while True:
            try:
                status, twins = read_status(app, slug)
                owned = False
                if status.get('state') != 'running' and not status.get('paused_for_search'):
                    previous = status.get('started_at')
                    status = app.request('/api/autopilot', {'slug': slug, 'action': 'start'}).get('autopilot') or {}
                    if status.get('state') != 'running' and (not status.get('started_at') or status.get('started_at') == previous):
                        raise RuntimeError('Autopilot did not start; check for an active cross-game search.')
                    owned = True
                last, printed = None, 0
                while True:
                    state = status.get('state')
                    if state != 'running' and not status.get('paused_for_search'):
                        if state != 'done':
                            raise RuntimeError(f'Autopilot ended with state {state or "unknown"}.')
                        print(f'  finished: {finished(status)}', flush=True)
                        if status.get('no_drafts'):
                            print(f'  Drafts unavailable: {status["no_drafts"]}', flush=True)
                        return
                    line = describe(status, twins)
                    phase_changed = last is None or line.split(':')[0] != last.split(':')[0]
                    if line != last and (phase_changed or time.monotonic() - printed >= PRINT_EVERY):
                        print(f'  {line}', flush=True)
                        last, printed = line, time.monotonic()
                    time.sleep(interval)
                    status, twins = read_status(app, slug)
            except Reconnected:
                # A restarted app retains the last finished status, but not its in-flight Autopilot.
                continue
    except KeyboardInterrupt:
        if owned:
            try:
                app.request('/api/autopilot', {'slug': slug, 'action': 'stop'})
                print('\nStopping Autopilot; completed work is saved.', file=sys.stderr)
            except (OSError, RuntimeError, Reconnected):
                print('\nCould not confirm cancellation; stop Autopilot in the app.', file=sys.stderr)
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--home', type=Path, help='the app\'s data home (default: DECOMP_HOME, else the running app\'s)')
    parser.add_argument('--project', action='append', metavar='SLUG')
    parser.add_argument('--progress-file', type=Path)
    args = parser.parse_args()
    args.home = args.home or default_home()
    app = App(args.home)
    path = args.progress_file or app.home / '.decomp' / 'autopilot-batch.json'
    try:
        projects = app.read('/api/projects?brief=1')
        state = queue(path, projects, args.project)
        while state['remaining']:
            slug = state['remaining'][0]
            print(f'{slug}: {len(state["remaining"])} projects remaining', flush=True)
            run_project(app, slug)
            finish_project(path, state)
        print('All projects completed. The next run starts from the first project.')
        return 0
    except KeyboardInterrupt:
        return 130
    except (OSError, ValueError, KeyError, RuntimeError) as error:
        print(f'Autopilot batch stopped: {error}. Progress is saved in {path}.', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
