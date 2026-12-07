"""The native records (gateway/src/deep_records.rs) are the rows `app/deep_records.py` writes, row for row.

Both writers get the same items on two identical project databases and the rows are compared: the counters, the changed spans
(`last_edits`, which depends on a port of `difflib.SequenceMatcher` with `autojunk` and on `splitlines`), and the saved output
history, byte for byte (the Rust side writes `json.dumps`' format). Sources are chosen to hit what makes a diff hard to port: 200 or
more lines with popular lines, non-ASCII text, CRLF and form feeds, more than eight changed spans, a history longer than it keeps.
Skipped unless the gateway is built."""
import hashlib
import json
import random
import subprocess
from pathlib import Path

import pytest

from decompnet.app import deep_records, experiment_evidence
from decompnet.app.engine import RomNetwork

GATEWAY = Path(__file__).resolve().parent.parent / 'gateway' / 'target'
BASE = 'int f0(void) {\n    return 1;\n}\n'


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


def binary():
    found = [path for path in (GATEWAY / 'release' / 'decomp-mcp-gateway', GATEWAY / 'checkout' / 'decomp-mcp-gateway',
                               Path('/tmp/dp-target/checkout/decomp-mcp-gateway')) if path.is_file()]
    if not found:
        pytest.skip('the gateway is not built')
    return str(found[0])


def run_rust(request):
    answer = subprocess.run([binary(), 'deep-records'], input=request, capture_output=True, text=True, timeout=120)
    assert answer.returncode == 0, answer.stdout + answer.stderr
    return json.loads(answer.stdout)


def project(tmp_path, name, best):
    (tmp_path / name).mkdir(exist_ok=True)
    net = RomNetwork(tmp_path / name / 'db.sqlite', tmp_path / name)
    with net.store.tx() as db:
        pid = db.execute('INSERT INTO projects(slug,name,arch,root,config) VALUES(?,?,?,?,?)',
                         ('game', 'Example', 'mips', str(tmp_path), json.dumps({'platform': 'n64'}))).lastrowid
        db.execute('INSERT INTO functions(project_id,name,status,size,vram,best_source,best_score) VALUES(?,?,?,?,?,?,?)',
                   (pid, 'f0', 'open', 16, 0x80001000, best, 500))
    return net


def snapshot(net):
    fn = net._function('f0', 'game')
    store = net.project_store(fn['project_id'])
    effects = [dict(row) for row in store.all('SELECT * FROM repair_input_effects WHERE function_id=? ORDER BY scope,family', fn['id'])]
    for row in effects:
        row.pop('updated_at')
    saved = store.one('SELECT value FROM settings WHERE key=?', 'agent-output-history:' + str(fn['id']))
    return effects, saved['value'] if saved else None


def both(tmp_path, items, bases=None, best=BASE):
    """Write `items` with Python on one database and with the gateway on an identical one: both snapshots."""
    python = project(tmp_path, 'python', best)
    rust = project(tmp_path, 'rust', best)
    proj, fn = python.project_row('game'), python._function('f0', 'game')
    scope = experiment_evidence.build_scope(python, proj, fn)
    written = deep_records.write(python, proj, fn, items, bases)
    other = rust._function('f0', 'game')
    request = json.dumps({'db': rust.project_store(other['project_id']).path, 'function': other['id'], 'scope': scope,
                          'items': items, 'bases': bases or {}})
    reply = run_rust(request)
    assert reply['written'] == written
    # the function's id is the same in both (one function, first row), so the rows compare as they are
    return snapshot(python), snapshot(rust)


def item(source, family, score, output=None, prior=None, baseline=500, base=None, elapsed=3):
    return {'source': source, 'family': family, 'score': score, 'output': output, 'prior': prior, 'baseline': baseline,
            'base': base or sha(BASE), 'elapsed_ms': elapsed}


def same(tmp_path, items, **options):
    python, rust = both(tmp_path, items, **options)
    assert python[0], 'the test should have counted something'
    assert rust[0] == python[0]  # every column but the time, `last_edits` byte for byte
    assert rust[1] == python[1]  # the history setting, byte for byte
    return python


def lines(count, change=()):
    return ''.join(f'    x = x + {n if n in change else 1};\n' for n in range(count))


def test_small_candidates_of_every_outcome(tmp_path):
    items = [item(BASE.replace('1', '2'), 'reorder', 700, 'rs1:a', 'rs1:base'), item(BASE.replace('1', '3'), 'reorder', 700, 'rs1:base', 'rs1:base'),
             item(BASE.replace('1', '4'), 'swap', None), item(BASE.replace('1', '5'), 'swap', 20, 'rs1:b', 'rs1:base'),
             item(BASE, 'baseline', 500, 'rs1:base', 'rs1:base'), item(BASE.replace('1', '6'), '', 9, 'rs1:c')]
    effects, history = same(tmp_path, items)
    assert {row['family'] for row in effects} == {'reorder', 'swap'} and history


def test_a_long_function_with_many_repeated_lines_is_diffed_with_autojunk(tmp_path):
    """200 lines or more: the popular lines are left out of the index and matches grow through them (difflib's `autojunk`)."""
    best = 'void f0(void) {\n' + lines(260) + '}\n'
    random.seed(7)
    items = []
    for n in range(12):
        changed = {random.randrange(260) for _ in range(random.randrange(1, 14))}
        candidate = 'void f0(void) {\n' + lines(260, changed) + '}\n'
        items.append(item(candidate, f'family{n % 3}', 600 + n, f'rs1:{n}', 'rs1:base', base=sha(best)))
    effects, history = same(tmp_path, items, bases={sha(best): best}, best=best)
    assert all(json.loads(row['last_edits']) for row in effects)


def test_unusual_text_is_measured_in_characters_and_split_like_python(tmp_path):
    best = 'int é(void) {\r\n    return 1;\r\n}\x0c\n'
    texts = ['int é(void) {\r\n    return 2;\r\n}\x0c\n', 'int ü(void) {\r    return 1;\r\n} \n',
             'int é(void) {\n\n\n    return 1;\n}\x0c\n\x0b', '', 'x\x1c\x1d\x1e\u0085y\n']
    items = [item(text, 'unicode', 700 + n, f'rs1:{n}', 'rs1:base', base=sha(best)) for n, text in enumerate(texts)]
    same(tmp_path, items, bases={sha(best): best}, best=best)


def test_more_than_eight_changed_spans_keep_the_first_eight(tmp_path):
    best = ''.join(f'line {n}\n' for n in range(60))
    candidate = ''.join(f'other {n}\n' if n % 3 == 0 else f'line {n}\n' for n in range(60))
    effects, _ = same(tmp_path, [item(candidate, 'many', 600, 'rs1:x', 'rs1:y', base=sha(best))], bases={sha(best): best}, best=best)
    assert len(json.loads(effects[0]['last_edits'])) == 8


def test_the_history_keeps_the_newest_24_and_a_base_not_given_is_the_saved_best(tmp_path):
    items = [item(BASE.replace('1', str(10 + n)), 'reorder', 600 + n, f'rs1:{n}', 'rs1:base') for n in range(30)]
    effects, history = same(tmp_path, items)  # no `bases`: every item measured against the function's saved best
    assert len(json.loads(history)['history']) == 24 and effects[0]['attempted'] == 30


def test_a_batch_in_two_halves_adds_up_in_both(tmp_path):
    first = [item(BASE.replace('1', str(10 + n)), 'reorder', 600 + n, f'rs1:{n}', 'rs1:base') for n in range(5)]
    second = [item(BASE.replace('1', str(20 + n)), 'reorder', 400 + n, f'rs1:{n + 9}', 'rs1:base') for n in range(5)]
    python, rust = project(tmp_path, 'python', BASE), project(tmp_path, 'rust', BASE)
    proj, fn = python.project_row('game'), python._function('f0', 'game')
    scope = experiment_evidence.build_scope(python, proj, fn)
    other = rust._function('f0', 'game')
    for half in (first, second):
        deep_records.write(python, proj, python._function('f0', 'game'), half, None)
        reply = run_rust(json.dumps({'db': rust.project_store(other['project_id']).path, 'function': other['id'], 'scope': scope,
                                     'items': half, 'bases': {}}))
        assert reply['written'] == 5
    assert snapshot(rust) == snapshot(python)


def test_the_app_and_two_children_writing_the_same_function_lose_nothing(tmp_path):
    """The app's writer (behind its writer lock), and two gateway processes, all on one project database at once: every trial is
    counted once and the history holds the newest 24, none torn. (The app forgets its held history before each write, as the Python
    judge does when a Rust child shares the function's history.)"""
    import threading

    from decompnet.app import search_evidence
    net = project(tmp_path, 'shared', BASE)
    proj, fn = net.project_row('game'), net._function('f0', 'game')
    scope = experiment_evidence.build_scope(net, proj, fn)
    db = net.project_store(fn['project_id']).path
    errors = []

    def batch(tag, count):
        return [item(BASE.replace('1', f'{tag}{n}'), 'reorder', 600 + n, f'rs1:{tag}{n}', 'rs1:base') for n in range(count)]

    def app():
        try:
            for round_ in range(6):
                search_evidence.forget_history(net.project_store(fn['project_id']), fn['id'])
                deep_records.write(net, proj, net._function('f0', 'game'), batch(f'a{round_}', 5), None)
        except Exception as error:  # noqa: BLE001
            errors.append(error)

    def child(name):
        try:
            for round_ in range(6):
                run_rust(json.dumps({'db': db, 'function': fn['id'], 'scope': scope, 'items': batch(f'{name}{round_}', 5), 'bases': {}}))
        except Exception as error:  # noqa: BLE001
            errors.append(error)

    threads = [threading.Thread(target=app), threading.Thread(target=child, args=('b',)), threading.Thread(target=child, args=('c',))]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=120)
    assert not errors, errors
    effects, history = snapshot(net)
    assert effects[0]['attempted'] == 90 and effects[0]['worse'] == 90
    assert len(json.loads(history)['history']) == 24


def _improvement_snapshot(net):
    fn = net._function('f0', 'game')
    store = net.project_store(fn['project_id'])
    fn_row = dict(store.one(
        'SELECT status, best_score, best_source, best_agent_id, attempts FROM main.functions WHERE id=?', fn['id']))
    if isinstance(fn_row['best_source'], bytes):
        fn_row['best_source'] = ('blob', fn_row['best_source'].hex())
    attempts = [dict(r) for r in store.all(
        'SELECT function_id, agent_id, score, compiled, context_version, source, source_hash, source_digest, '
        'via, handoff_inputs, diff_digest, score_before, score_improved, steering '
        'FROM main.attempts WHERE function_id=? ORDER BY id', fn['id'])]
    payloads = {}
    for r in store.all('SELECT hash, payload, raw_bytes FROM text_payloads ORDER BY hash'):
        import zlib
        payloads[r['hash']] = (r['raw_bytes'], zlib.decompress(r['payload']).decode('utf-8'))
    dirty = store.one('SELECT functions FROM progress_dirty WHERE project_id=?', fn['project_id'])
    return fn_row, attempts, payloads, bool(dirty and dirty['functions'])


def test_native_improvement_commit_matches_network_record_for_small_and_large_sources(tmp_path):
    """Differential test: Rust `commit_improvement` writes the exact same `attempts`, `text_payloads`, `functions`,
    and `progress_dirty` state as `Network._record(..., matched=False, via='permuter')`."""
    python = project(tmp_path, 'imp-py', BASE)
    rust = project(tmp_path, 'imp-rs', BASE)
    # Mark both projects as ROM mode so `progress_dirty` triggers fire identically.
    for net in (python, rust):
        with net.store.tx() as db:
            db.execute("UPDATE projects SET config=? WHERE slug='game'", (json.dumps({'kind': 'rom', 'platform': 'n64'}),))
            db.execute("INSERT OR IGNORE INTO context_versions(project_id, version, header) VALUES(1, 3, '/* ctx */')")
            db.execute("UPDATE functions SET n_insns=10 WHERE name='f0'")
    py_agent, _ = python.local_agent('permuter-1')
    rs_agent, _ = rust.local_agent('permuter-1')
    assert py_agent.id == rs_agent.id

    small = 'int f0(void) {\n    return 2;\n}\n'
    large = 'int f0(void) {\n' + ('    int x = 1;\n' * 50) + '    return 3;\n}\n'
    assert len(large.encode()) >= 512

    for score, source in ((300, small), (120, large), (250, 'int f0(void) {\n    return 9;\n}\n')):
        py_fn = python._function('f0', 'game')
        python._record(py_fn, py_agent, score, source, 3, matched=False, via='permuter')

        rs_fn = rust._function('f0', 'game')
        reply = run_rust(json.dumps({
            'cmd': 'commit_improvement',
            'db': rust.project_store(rs_fn['project_id']).path,
            'function': rs_fn['id'],
            'agent_id': rs_agent.id,
            'score': score,
            'source': source,
            'context_version': 3,
        }))
        expected_outcome = 'stale' if score == 250 else 'improved'
        assert reply['outcome'] == expected_outcome, reply

    py_fn_row, py_attempts, py_payloads, py_dirty = _improvement_snapshot(python)
    rs_fn_row, rs_attempts, rs_payloads, rs_dirty = _improvement_snapshot(rust)
    assert rs_fn_row == py_fn_row
    assert rs_fn_row['best_score'] == 120
    assert rs_fn_row['best_source'] == ('blob', sha(large))
    assert rs_attempts == py_attempts
    assert [a['score_improved'] for a in rs_attempts] == [1, 1, 0]
    assert rs_payloads == py_payloads
    assert sha(large) in rs_payloads
    assert rs_dirty == py_dirty is True

    # Concurrent match guard: once matched, Rust refuses to overwrite and writes no attempt.
    rs_fn = rust._function('f0', 'game')
    with rust.project_store(rs_fn['project_id']).tx() as db:
        db.execute("UPDATE functions SET status='matched', best_score=0 WHERE id=?", (rs_fn['id'],))
    reply = run_rust(json.dumps({
        'cmd': 'commit_improvement',
        'db': rust.project_store(rs_fn['project_id']).path,
        'function': rs_fn['id'],
        'agent_id': rs_agent.id,
        'score': 10,
        'source': 'int f0(void) {\n    return 4;\n}\n',
        'context_version': 3,
    }))
    assert reply == {'outcome': 'not_open', 'status': 'matched'}
    assert len(_improvement_snapshot(rust)[1]) == 3


def test_native_improvements_opt_out_and_improved_event_hook(monkeypatch):
    import queue
    import time

    from decompnet.app import rust_permuter
    monkeypatch.delenv('DECOMP_RUST_NATIVE_IMPROVEMENTS', raising=False)
    assert rust_permuter.native_improvements_enabled() is True
    for off in ('0', 'off', 'false', 'no', 'OFF'):
        monkeypatch.setenv('DECOMP_RUST_NATIVE_IMPROVEMENTS', off)
        assert rust_permuter.native_improvements_enabled() is False

    # _loop handles non-blocking `improved` events without error and fires `on_improved`.
    events = queue.Queue()
    events.put({'type': 'improved', 'function_id': 7, 'score': 40, 'family': 'reorder'})
    events.put({'type': 'done', 'reason': 'exhausted', 'tried': 5, 'compiled': 5, 'best': 40, 'message': ''})
    seen = []

    class DummyLog:
        def __call__(self, text):
            pass

        def check_cancel(self):
            pass

    state = {'tried': 0, 'best': 100, 'match': None, 'done': None, 'started': True, 'extensions': 0}
    rust_permuter._loop(None, events, [], state, DummyLog(), 1.0, 50, time.monotonic(), on_improved=seen.append)
    assert seen == [{'type': 'improved', 'function_id': 7, 'score': 40, 'family': 'reorder'}]
    assert state['done']['reason'] == 'exhausted'
