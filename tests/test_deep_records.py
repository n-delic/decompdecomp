"""app/deep_records.py: the rows a natively judged candidate leaves are the rows `Search._score` leaves.

The first half writes records for made-up candidates and reads the rows back (no compiler needed). The second half is the
differential test: on the N64 demo, with its real compiler, a list of candidates is judged two ways, once by the app's own
`Search._score` (a deep search's trial, `experiment_evidence.measured` and `search_evidence.remember` included) and once natively
(`decomp-mcp-gateway deep-judge-score`, then `deep_records.write`), and the rows both leave are compared. The one difference is the
output fingerprint's value (see deep_records.py); what is compared is everything else and the shape of the fingerprints (which
candidates share one). Skipped without the demo's compiler or a built gateway."""
import hashlib
import json
import os

import pytest

from decompnet import scoring
from decompnet.app import deep_judge_worker, deep_records, experiment_evidence, search_evidence, trial_bookkeeping
from decompnet.app.engine import RomNetwork

from .test_consoles import _function
from .test_deep_judge_plan import Native, demo, variants  # noqa: F401  (the demo fixture builds the project once)

BASE = 'int f0(void) { return 1; }'


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


@pytest.fixture
def game(tmp_path):
    net = RomNetwork(tmp_path / 'db.sqlite', tmp_path)
    with net.store.tx() as db:
        pid = db.execute('INSERT INTO projects(slug,name,arch,root,config) VALUES(?,?,?,?,?)',
                         ('game', 'Example', 'mips', str(tmp_path), json.dumps({'platform': 'n64'}))).lastrowid
        db.execute('INSERT INTO functions(project_id,name,status,size,vram,best_source,best_score) VALUES(?,?,?,?,?,?,?)',
                   (pid, 'f0', 'open', 16, 0x80001000, BASE, 50))
    return net


def rows(net, slug, name):
    proj, fn = net.project_row(slug), net._function(name, slug)
    store = experiment_evidence.prepare(net, fn['project_id'])  # the table exists once a family was counted; reading must not need that
    effects = [{key: row[key] for key in ('family', 'attempted', 'no_edit', 'same_output', 'worse', 'failed', 'improved', 'last_edits')}
               for row in store.all('SELECT * FROM repair_input_effects WHERE function_id=? ORDER BY family', fn['id'])]
    saved = store.one('SELECT value FROM settings WHERE key=?', 'agent-output-history:' + str(fn['id']))
    history = json.loads(saved['value'])['history'] if saved else []
    return proj, fn, effects, history


def item(source, family, score, output=None, prior=None, baseline=50, base=None):
    return {'source': source, 'family': family, 'score': score, 'output': output, 'prior': prior, 'baseline': baseline,
            'base': base or sha(BASE), 'elapsed_ms': 3}


def test_every_kind_of_outcome_is_counted_under_its_family(game):
    proj, fn = game.project_row('game'), game._function('f0', 'game')
    items = [item('int f0(void) { return 2; }', 'reorder', 70, 'rs1:a', 'rs1:base'),   # a worse miss
             item('int f0(void) { return 3; }', 'reorder', 70, 'rs1:base', 'rs1:base'),  # the base's own output again
             item('int f0(void) { return 4; }', 'swap', None),                          # did not compile
             item('int f0(void) { return 5; }', 'swap', 20, 'rs1:b', 'rs1:base'),      # better than the best of 50
             item(BASE, 'baseline', 50, 'rs1:base', 'rs1:base')]                        # the base itself: measured, not a trial
    assert deep_records.write(game, proj, fn, items, {sha(BASE): BASE}) == 4
    _, _, effects, history = rows(game, 'game', 'f0')
    by = {row['family']: row for row in effects}
    assert (by['reorder']['attempted'], by['reorder']['worse'], by['reorder']['same_output'], by['reorder']['failed']) == (2, 2, 1, 0)
    assert (by['swap']['attempted'], by['swap']['failed'], by['swap']['improved']) == (2, 1, 1)
    assert 'baseline' not in by and 'widen' not in by
    assert json.loads(by['reorder']['last_edits'])  # the spans that changed, as `experiment_evidence.edits` finds them
    # the output history keeps compiled misses that did not match, newest last, under the family that made them (not the base itself,
    # which was never compiled as a trial, and not a candidate that did not compile)
    assert [(entry[0], entry[1], entry[2]) for entry in history] == [
        (sha('int f0(void) { return 2; }'), 'rs1:a', 'reorder'), (sha('int f0(void) { return 3; }'), 'rs1:base', 'reorder'),
        (sha('int f0(void) { return 5; }'), 'rs1:b', 'swap')]


def test_a_second_batch_adds_to_the_counts_and_the_history_and_a_batch_is_one_transaction(game):
    proj, fn = game.project_row('game'), game._function('f0', 'game')
    store = game.project_store(fn['project_id'])
    writes = []
    original = store.tx

    def counting(*args, **kwargs):
        writes.append(1)
        return original(*args, **kwargs)

    deep_records.write(game, proj, fn, [item('int f0(void) { return 2; }', 'reorder', 70, 'rs1:a')], {})
    store.tx = counting
    try:
        deep_records.write(game, proj, fn, [item(f'int f0(void) {{ return {n}; }}', 'reorder', 70, f'rs1:{n}') for n in range(10, 40)], {})
    finally:
        store.tx = original
    _, _, effects, history = rows(game, 'game', 'f0')
    assert effects[0]['attempted'] == 31 and len(history) == 24 + 0 or len(history) <= search_evidence.HISTORY
    assert len(writes) <= 2, 'thirty candidates are written in a handful of transactions, not one each'


def test_a_candidate_with_no_family_leaves_only_the_output_history(game):
    proj, fn = game.project_row('game'), game._function('f0', 'game')
    deep_records.write(game, proj, fn, [item('int f0(void) { return 2; }', '', 70, 'rs1:a')], {})
    _, _, effects, history = rows(game, 'game', 'f0')
    assert effects == [] and [entry[2] for entry in history] == ['manual']


def test_the_base_a_batch_names_is_what_the_edit_is_measured_against(game):
    proj, fn = game.project_row('game'), game._function('f0', 'game')
    other = 'int f0(void) { return 9; }'
    assert deep_records.write(game, proj, fn, [item('int f0(void) { return 9; }', 'swap', 70, 'rs1:a', base=sha(other))], {sha(other): other}) == 0
    deep_records.write(game, proj, fn, [item('int f0(void) { return 8; }', 'swap', 70, 'rs1:a', base=sha(other))], {sha(other): other})
    _, _, effects, _ = rows(game, 'game', 'f0')
    assert effects[0]['attempted'] == 1, 'a candidate equal to its own base is not a trial; one that differs from it is'
    assert json.loads(effects[0]['last_edits']), 'and what changed is measured against the base the batch names, not the saved best'


def test_the_judge_process_writes_records_and_counts_candidates_under_the_family(game, monkeypatch):
    """The `records` command and the `family` of a request, through `serve`: what the Rust process sends."""
    seen = []

    class Fake:
        def __call__(self, source, family=None):
            seen.append((source, family))
            return {'score': 60, 'matched': False}

        def records(self, items, bases):
            seen.append(('records', len(items), sorted(bases)))
            return len(items)

    lines = [json.dumps({'id': 1, 'source': 'a', 'family': 'swap'}), json.dumps({'id': 2, 'source': 'b'}),
             json.dumps({'cmd': 'records', 'items': [{'source': 'x'}], 'bases': {'k': 'v'}}), json.dumps({'cmd': 'shutdown'})]
    out = []

    class Sink:
        def write(self, text):
            out.append(json.loads(text))

        def flush(self):
            pass

    deep_judge_worker.serve(Fake(), lines, Sink())
    assert seen == [('a', 'swap'), ('b', None), ('records', 1, ['k'])]
    assert out[2] == {'cmd': 'records', 'written': 1} and out[0]['score'] == 60


def test_a_records_failure_is_an_answer_never_the_end_of_the_search():
    class Broken:
        def __call__(self, source, family=None):
            return {'score': None, 'matched': False}

        def records(self, items, bases):
            raise RuntimeError('database is locked')

    out = []

    class Sink:
        def write(self, text):
            out.append(json.loads(text))

        def flush(self):
            pass

    deep_judge_worker.serve(Broken(), [json.dumps({'cmd': 'records', 'items': [{}]}), json.dumps({'id': 7, 'source': 's'})], Sink())
    assert out[0]['written'] == 0 and 'database is locked' in out[0]['error'] and out[1]['id'] == 7


# ---- the differential test, on the N64 demo with its real compiler -----------------------------------------------------------

NO_BEST = 10**9


def reference_rows(net, slug, name, base, candidates, families):
    """What the app leaves: `Search._score` for each candidate under its family (the scoring of `_score_work`, without keeping an
    improvement, which the native path leaves to the app's judge)."""
    from decompnet.app import deep_permuter
    from decompnet.app.random_safety import invalid_candidate_call
    from decompnet.repair_feedback import trial

    judge = deep_judge_worker.NetJudge(net, slug, name)
    search = judge.search

    def work(agent, proj, fn, source, best, fork):
        search._trial_outcome, search._compact_trial, search._trial_output = 'unscored', False, None
        context = net._context(proj['id'], fn['unit'])
        if source != fn['best_source'] and invalid_candidate_call(source, fn['name'], context['header']):
            return None
        result = net._compile(proj, context['header'], source, fn)
        if not result.ok:
            search._trial_outcome = 'compile_failed'
            return None
        candidate, verdict, _ = net._evaluate(fn, proj, result.obj)
        if candidate is None:
            return None
        diff = scoring.diff(net._target_obj(fn, proj), candidate)
        if verdict is not None:
            diff = scoring.DiffResult(0 if verdict else max(1, diff.score), diff.max_score, diff.rows, verdict)
        search._trial_outcome = 'scored'
        search._trial_output = experiment_evidence.output(candidate)
        return 0 if diff.bytes_match else max(1, diff.score)

    search._score_work = work
    proj, fn = net.project_row(slug), net._function(name, slug)
    best = fn['best_score'] if fn['best_score'] is not None else NO_BEST
    scores = []
    with trial_bookkeeping.scope():
        search._score(judge.agent, proj, fn, base, best, judge.fork)  # the baseline: its output is what later candidates are compared with
        for source, family in zip(candidates, families):
            with trial({'kind': 'deep local repair', 'family': family}):
                scores.append(search._score(judge.agent, proj, fn, source, best, judge.fork))
    assert deep_permuter.Search
    return scores


def clear(net, slug, name):
    fn = net._function(name, slug)
    store = net.project_store(fn['project_id'])
    with store.tx() as db:
        db.execute('DELETE FROM repair_input_effects WHERE function_id=?', (fn['id'],))
        db.execute('DELETE FROM settings WHERE key=?', ('agent-output-history:' + str(fn['id']),))
    search_evidence._HISTORY.clear()
    net.__dict__.pop('_repair_compile_outputs', None)
    trial_bookkeeping.written()


def shape(history):
    """Which history entries share an output, with the fingerprints themselves left out."""
    names, out = {}, []
    for digest, output, family in history:
        out.append((digest, family, names.setdefault(output, len(names))))
    return out


def test_native_records_are_the_rows_the_apps_own_judging_leaves(demo, tmp_path):  # noqa: F811
    net, slug, symbols = demo
    name, base = _function(net, slug, symbols, 'checksum_save')
    if deep_records is None:
        pytest.skip('unreachable')
    from decompnet.app import deep_judge_plan
    prepared = deep_judge_plan.prepare(net, slug, name)
    if prepared is None:
        pytest.skip('the native judge is not eligible for this project here')
    plan_path, stage = prepared
    # Each distinct source once: the app counts only fresh trials (a repeated source is its search cache's), and the engine never proposes one twice.
    candidates = [candidate for candidate in dict.fromkeys(variants(base, name)) if candidate != base]  # the base is measured, not tried
    # A deep search starts from a saved draft with its score: that is the base every candidate is measured against.
    from .test_deep_judge_plan import app_score
    fn = net._function(name, slug)
    with net.project_store(fn['project_id']).tx() as db:
        db.execute('UPDATE functions SET best_source=?, best_score=? WHERE id=?', (base, app_score(net, slug, name, base), fn['id']))
    families = [('reorder', 'swap', 'widen')[index % 3] for index in range(len(candidates))]

    scores = reference_rows(net, slug, name, base, candidates, families)
    _, fn, want_effects, want_history = rows(net, slug, name)

    clear(net, slug, name)
    native = Native(plan_path)
    try:
        answers = [native.score(candidate) for candidate in candidates]
        base_output = native.score(base).get('output')
    finally:
        native.close()
        import shutil
        shutil.rmtree(stage, ignore_errors=True)
    proj, fn = net.project_row(slug), net._function(name, slug)
    best = fn['best_score'] if fn['best_score'] is not None else NO_BEST
    items = []
    for candidate, family, answer, expected in zip(candidates, families, answers, scores):
        if answer['result'] == 'declined':
            continue  # the app's judge writes those itself
        score = answer.get('score') if answer['result'] == 'scored' else None
        assert score == expected, (candidate, answer, expected)
        items.append({'source': candidate, 'family': family, 'score': score, 'output': answer.get('output'), 'prior': base_output,
                      'baseline': best, 'base': sha(base), 'elapsed_ms': 1})
    assert len(items) >= 8 and deep_records.write(net, proj, fn, items, {sha(base): base}) == len(items)
    _, _, got_effects, got_history = rows(net, slug, name)

    def comparable(effects):
        return [{key: value for key, value in row.items()} for row in effects]

    if os.environ.get('SHOW_ROWS'):
        print('\nEFFECTS', json.dumps(want_effects), '\nHISTORY', len(want_history), [entry[2] for entry in want_history])
    assert comparable(got_effects) == comparable(want_effects)
    assert shape(got_history) == shape(want_history)
    assert any(row['same_output'] for row in want_effects) and any(row['failed'] for row in want_effects)


def test_gateway_surface_needs_no_toolchain_to_import():
    """Importing this module (and the demo fixtures it borrows) must never need a compiler: only the tests above that use `demo` do."""
    assert callable(deep_records.write)
    assert RomNetwork


def test_the_saved_best_is_judged_without_a_family_and_every_other_candidate_under_its_own(game):
    """The engine's first candidate is the saved best itself. With a family the app's `measured` would call it "no edit" and give it no
    score, which the engine reads as a function that does not compile: it is measured as a baseline, and only the others are trials."""
    from decompnet.repair_feedback import current_trial

    judge = deep_judge_worker.NetJudge(game, 'game', 'f0')
    seen = []
    judge.search._score = lambda agent, proj, fn, source, best, fork: seen.append((source, (current_trial() or {}).get('family'))) or 33
    assert judge(BASE, family='baseline') == {'score': 33, 'matched': False}
    assert judge('int f0(void) { return 2; }', family='swap')['score'] == 33
    assert judge('int f0(void) { return 3; }')['score'] == 33
    assert seen == [(BASE, None), ('int f0(void) { return 2; }', 'swap'), ('int f0(void) { return 3; }', None)]


def test_judge_workers_started_together_share_one_agent_name(game, monkeypatch):
    """The Rust process starts one judge per worker at the same moment; the registration of the one name can lose the race."""
    from decompnet.network import NetworkError

    real, calls = game.local_agent, []

    def racing(name):
        calls.append(name)
        if len(calls) == 1:
            real(name)  # the other worker got there first
            raise NetworkError('That agent name is taken')
        return real(name)

    monkeypatch.setattr(game, 'local_agent', racing)
    judge = deep_judge_worker.NetJudge(game, 'game', 'f0')
    assert len(calls) == 2 and judge.agent.id
