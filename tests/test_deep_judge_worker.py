"""app/deep_judge_worker.py: the JSON-lines judge the Rust deep-permute process drives."""
import io
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from decompnet.app import deep_judge_worker


def run(judge, *lines):
    sink = io.StringIO()
    deep_judge_worker.serve(judge, io.StringIO(''.join(line + '\n' for line in lines)), sink)
    return [json.loads(line) for line in sink.getvalue().splitlines()]


def test_each_request_is_answered_with_its_id():
    answers = run(lambda source: {'score': len(source), 'matched': source == ''},
                  json.dumps({'id': 1, 'source': 'abc'}), json.dumps({'id': 2, 'source': ''}))
    assert answers == [{'id': 1, 'score': 3, 'matched': False}, {'id': 2, 'score': 0, 'matched': True}]


def test_shutdown_ends_after_the_request_it_is_on():
    answers = run(lambda source: {'score': 1}, json.dumps({'id': 1, 'source': 'x'}), json.dumps({'cmd': 'shutdown'}),
                  json.dumps({'id': 2, 'source': 'y'}))
    assert [answer['id'] for answer in answers] == [1]


def test_a_failing_candidate_is_its_own_answer_not_the_end():
    def judge(source):
        if source == 'bad':
            raise ValueError('boom')
        return {'score': 5}
    answers = run(judge, json.dumps({'id': 1, 'source': 'bad'}), 'not json', json.dumps({'id': 2, 'source': 'ok'}))
    assert answers[0]['score'] is None and 'ValueError: boom' in answers[0]['error']
    assert answers[1] == {'id': 2, 'score': 5, 'matched': False}


def test_a_fatal_answer_ends_the_worker():
    answers = run(lambda source: {'fatal': 'f is matched, not open any more'}, json.dumps({'id': 1, 'source': 'x'}),
                  json.dumps({'id': 2, 'source': 'y'}))
    assert len(answers) == 1 and answers[0]['fatal'].startswith('f is matched')


GATEWAY = Path(__file__).resolve().parent.parent / 'gateway' / 'target'


def test_the_rust_process_drives_this_worker_end_to_end(tmp_path):
    """The built gateway's `deep-permute` with a fake engine-free judge: skipped unless a gateway binary is built."""
    candidates = [path for path in (GATEWAY / 'checkout' / 'decomp-mcp-gateway', GATEWAY / 'release' / 'decomp-mcp-gateway',
                                    Path('/tmp/dp-target/checkout/decomp-mcp-gateway')) if path.is_file()]
    if not candidates:
        pytest.skip('the gateway is not built')
    import sqlite3
    base = 'int f(int a) {\n    int x;\n    x = a + 1;\n    g(x);\n    return x;\n}'
    target = 'int f(int a) {\n    int x;\n    g(x);\n    x = a + 1;\n    return x;\n}'
    db = tmp_path / 'p.sqlite3'
    with sqlite3.connect(db) as conn:
        conn.execute('CREATE TABLE functions(id INTEGER PRIMARY KEY, name TEXT, status TEXT, best_score INTEGER, best_source TEXT)')
        conn.execute("INSERT INTO functions VALUES(1,'f','open',40,?)", (base,))
    judge = tmp_path / 'judge.py'
    judge.write_text(
        'import sys, json\nfrom decompnet.app.deep_judge_worker import serve\nT = %r\n'
        'serve(lambda s: {"score": 0 if s == T else 10, "matched": s == T})\n' % target)
    python = shutil.which('python3') or 'python3'
    argv = json.dumps([python, str(judge)])
    env = {**os.environ, 'PYTHONPATH': str(Path(__file__).resolve().parent.parent / 'src')}
    # stdin stays open while it works: its closing is how a supervisor that went away stops the search
    with subprocess.Popen([str(candidates[0]), 'deep-permute', '--project-db', str(db), '--function', 'f', '--minutes', '1',
                           '--max-variants', '50', '--profile', '1', '--workers', '2', '--judge-argv', argv],
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env) as process:
        output = process.stdout.read()
        process.stdin.close()
        process.wait(timeout=30)
        done = subprocess.CompletedProcess(process.args, process.returncode, output, process.stderr.read())
    events = [json.loads(line) for line in done.stdout.splitlines()]
    assert done.returncode == 0, done.stderr
    assert events[0]['type'] == 'start' and events[-1]['reason'] == 'match'


def test_the_net_judge_records_through_the_permuters_own_score(monkeypatch):
    """Judging goes through `Search._score` (so attempts, the best and a match are written as the Python search writes them)."""
    from decompnet.app.permute import Permuter
    from tests.test_deep_permuter import setup
    net = setup(monkeypatch)
    calls = []

    def judge(self, agent, proj, fn, source, best, fork):
        calls.append((source, best))
        score = {'better': 20, 'exact': 0}.get(source, 100)
        if score < best:
            with net.store.tx() as db:
                db.execute('UPDATE functions SET best_score=?,best_source=?,status=? WHERE id=?',
                           (score, source, 'matched' if score == 0 else 'open', fn['id']))
        return score
    monkeypatch.setattr(Permuter, '_score', judge)
    worker = deep_judge_worker.NetJudge(net, 'game', 'f')
    assert worker('worse') == {'score': 100, 'matched': False}
    assert worker('better') == {'score': 20, 'matched': False}
    assert net.function()['best_source'] == 'better'
    assert worker('worse again') == {'score': 100, 'matched': False}
    assert worker('exact') == {'score': 0, 'matched': True}
    assert net.function()['status'] == 'matched'
    assert [best for _, best in calls][1:3] == [40, 20]  # each judged against the function's best at that moment
    assert worker('anything')['fatal'].endswith('not open any more')


def test_a_search_limit_while_judging_ends_the_search_instead_of_failing_the_candidate(monkeypatch, caplog):
    """An exact source/compiler pair that waits for the user's approval raises SearchLimit from `_score`: the answer is `fatal`
    (the Rust search ends with it) carrying its words, and no crash is logged."""
    from decompnet.app.deep_permuter import SearchLimit
    from decompnet.app.permute import Permuter
    from tests.test_deep_permuter import setup
    net = setup(monkeypatch)

    def judge(self, agent, proj, fn, source, best, fork):
        raise SearchLimit('Exact match found with gcc -O2; it waits for your approval')
    monkeypatch.setattr(Permuter, '_score', judge)
    worker = deep_judge_worker.NetJudge(net, 'game', 'f')
    with caplog.at_level('ERROR'):
        answer = worker('candidate')
    assert answer == {'fatal': deep_judge_worker.SEARCH_LIMIT + 'Exact match found with gcc -O2; it waits for your approval'}
    assert not [record for record in caplog.records if record.levelname == 'ERROR']


def test_a_judge_that_shares_the_history_with_the_rust_process_forgets_its_copy_and_writes_at_once(monkeypatch):
    """The Rust process writes the output history too: this process's held copy would erase it when written back whole."""
    from decompnet.app import search_evidence, trial_bookkeeping
    from decompnet.app.permute import Permuter
    from tests.test_deep_permuter import setup
    net = setup(monkeypatch)
    monkeypatch.setattr(Permuter, '_score', lambda self, agent, proj, fn, source, best, fork: 100)
    events = []
    monkeypatch.setattr(search_evidence, 'forget_history', lambda store, function_id: events.append(('forget', function_id)))
    monkeypatch.setattr(trial_bookkeeping, 'flush', lambda store=None: events.append(('flush',)))
    shared = deep_judge_worker.NetJudge(net, 'game', 'f', True)
    shared('candidate')
    assert [event[0] for event in events] == ['forget', 'flush', 'forget']
    events.clear()
    alone = deep_judge_worker.NetJudge(net, 'game', 'f')  # every candidate judged here: batching stays, one transaction each would cost more
    alone('candidate')
    assert events == []


def test_forgetting_the_held_history_makes_the_next_write_read_the_saved_one(monkeypatch):
    from decompnet.app import search_evidence
    store = object()
    search_evidence._HISTORY[id(store), 5] = {'scope': 's', 'history': [['d', 'o', 'f']]}
    search_evidence._HISTORY[id(store), 6] = {'scope': 's', 'history': []}
    search_evidence.forget_history(store, 5)
    assert (id(store), 5) not in search_evidence._HISTORY and (id(store), 6) in search_evidence._HISTORY
    search_evidence.forget_history(store, 99)  # nothing held: nothing to do
    search_evidence._HISTORY.pop((id(store), 6), None)


def test_a_parity_note_is_kept_and_never_answered():
    class Judge:
        notes = []

        def __call__(self, source):
            return {'score': 4, 'matched': False}

        def parity(self, source, native, app):
            self.notes.append((source, native, app))
    judge = Judge()
    answers = run(judge, json.dumps({'cmd': 'parity', 'source': 'int f;', 'native': 3, 'app': 4}),
                  json.dumps({'id': 1, 'source': 'x'}))
    assert answers == [{'id': 1, 'score': 4, 'matched': False}]  # the Rust side reads replies by id: a reply here would desync it
    assert judge.notes == [('int f;', 3, 4)]
