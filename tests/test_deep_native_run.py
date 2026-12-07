"""The whole Rust `deep-permute` process on the N64 demo, with the real compiler: what it writes itself and what still needs the app.

Skipped without the demo's compiler or a built gateway. The child runs the native judge (`--judge rust`), the records are written by the
child (`--records-scope`), and the app's judge process is wrapped so the test can tell whether it was ever started:
 * a search that finds nothing to keep never starts it (it is started by the first candidate that could be kept);
 * the rows `Search._score` would leave are there all the same (`repair_input_effects`, the saved output history), written by the child.
"""
import json
import re
import shutil
import subprocess
import sys

import pytest

from decompnet.app import deep_judge_plan, experiment_evidence

from .test_consoles import _function
from .test_deep_judge_plan import _gateway, demo  # noqa: F401  (the demo fixture imports the project once)


def degrade(net, slug, symbols, function='checksum_save', old='(sum << 5) + sum', new='(sum << 4) + sum'):
    """The function with a saved draft that is not a match (what a deep search starts from)."""
    name, source = _function(net, slug, symbols, function)
    agent, _ = net.local_agent('native-run-agent')
    net.claim(agent, slug, name)
    draft = source.replace(old, new)
    assert draft != source
    net.attempt(agent, name, draft, slug)
    net.release(agent, name, '', slug)
    fn = net._function(name, slug)
    assert fn['status'] == 'open' and fn['best_source']
    return name, fn


def start(net, slug, name, fn, tmp_path, *, scope, workers=2, variants=40, minutes=1):
    prepared = deep_judge_plan.prepare(net, slug, name)
    if prepared is None:
        pytest.skip('the native judge is not eligible for this project here')
    plan_path, stage = prepared
    mark = tmp_path / 'app-judge-started'
    judge = ['/bin/sh', '-c', f'touch {mark}; exec "$0" "$@"', sys.executable, '-m', 'decompnet.app.deep_judge_worker', '--db', str(net.store.path),
             '--workspace', str(net.workspace), '--slug', slug, '--function', name, '--shared-history']
    command = [str(_gateway()), 'deep-permute', '--project-db', net.project_store(fn['project_id']).path, '--function', str(fn['id']),
               '--minutes', str(minutes), '--max-variants', str(variants), '--profile', '1', '--workers', str(workers), '--judge', 'rust',
               '--judge-plan', plan_path, '--judge-argv', json.dumps(judge)]
    if scope:
        command += ['--records-scope', scope]
    try:
        child = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        lines = []
        for line in child.stdout:
            lines.append(line)
            if '"type":"done"' in line.replace(' ', ''):
                break
        child.stdin.close()
        err = child.stderr.read()
        child.wait(timeout=60)
    finally:
        shutil.rmtree(stage, ignore_errors=True)
    events = [json.loads(line) for line in lines if line.startswith('{')]
    assert events[0]['type'] == 'start' and events[-1]['type'] == 'done' and events[-1]['reason'] != 'error', (lines, err[-1500:])
    return events, err, mark.exists()


def effects(net, fn):
    store = net.project_store(fn['project_id'])
    experiment_evidence.prepare(net, fn['project_id'])
    rows = store.all('SELECT family, attempted, failed, worse, improved FROM repair_input_effects WHERE function_id=? ORDER BY family', fn['id'])
    saved = store.one('SELECT value FROM settings WHERE key=?', 'agent-output-history:' + str(fn['id']))
    return [dict(row) for row in rows], (json.loads(saved['value']) if saved else None)


def test_the_child_writes_the_records_and_the_apps_judge_starts_only_for_what_could_be_kept(demo, tmp_path):  # noqa: F811
    net, slug, symbols = demo
    name, fn = degrade(net, slug, symbols)
    scope = experiment_evidence.build_scope(net, net.project_row(slug), fn)
    events, err, app_started = start(net, slug, name, fn, tmp_path, scope=scope)
    summary = re.search(r'native (\d+) judged here, (\d+) rejected by the source check, (\d+) did not compile, (\d+) judged by the app', err)
    assert summary, err
    judged_here, _, _, by_app = (int(group) for group in summary.groups())
    assert judged_here >= 1 and ' 0 disagreements' in err, err
    # the app's judge process exists exactly when something was handed to it
    assert app_started == (by_app > 0), (app_started, by_app, err)
    rows, history = effects(net, net._function(name, slug))
    assert rows, 'the child wrote the trial counters itself'
    assert sum(row['attempted'] for row in rows) >= judged_here - 1  # (the baseline is measured, not tried)
    assert history is None or history['scope'] == scope
    assert events[-1]['tried'] >= 1


def test_without_a_scope_the_apps_judge_writes_the_records_as_before(demo, tmp_path):  # noqa: F811
    net, slug, symbols = demo
    name, fn = degrade(net, slug, symbols)
    events, err, app_started = start(net, slug, name, fn, tmp_path, scope='')
    rows, _ = effects(net, net._function(name, slug))
    assert rows and ' 0 disagreements' in err, err
    assert app_started, 'the records go through the app judge, which therefore exists'
