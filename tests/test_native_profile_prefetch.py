"""native_profile_judge.prefetch: the first moves' (profile, source) pairs judged at once by the gateway, and `score` answering from them.

The first half needs no compiler: a stand-in gateway speaks `deep-judge-batch`, so what is tested is the Python side (a plan per profile, the
miss-only rule `score` already had, a pair that is exact, does not compile or is declined being left to the app's judge, one batch for
many pairs, the switches). The second half is the real gateway on the N64 demo: every miss the prefetch keeps is the score the app's own
judge (`_judge_with`) gives. Skipped without the demo's compiler or a built gateway."""
import stat
import sys
import types

import pytest

from decompnet.app import deep_judge_plan, native_profile_judge

from .test_consoles import _function
from .test_deep_judge_plan import _gateway, demo  # noqa: F401  (the demo fixture imports the project once)

FAKE = r'''#!{python}
import json, sys
if "--help" in sys.argv:
    print("usage: decomp-mcp-gateway deep-judge-batch [--workers N]")
    sys.exit(0)
with open(sys.argv[0] + ".batches", "a") as record:
    record.write(" ".join(sys.argv[1:]) + "\n")
for line in sys.stdin:
    job = json.loads(line)
    if "decline" in job["plan"]:
        reply = {{"result": "declined", "why": "no"}}
    elif "broken" in job["source"]:
        reply = {{"result": "failed"}}
    elif "exact" in job["source"]:
        reply = {{"result": "scored", "score": 0, "exact": True}}
    else:
        reply = {{"result": "scored", "score": len(job["source"]), "exact": False}}
    reply["id"] = job["id"]
    print(json.dumps(reply), flush=True)
'''
A = {'toolchain': 'gcc-2.7.2-kmc', 'flags': ['-O1']}
B = {'toolchain': 'gcc-2.7.2-kmc', 'flags': ['-O2']}
C = {'toolchain': 'gcc-2.7.2-kmc', 'flags': ['-O3']}
FN = {'name': 'f0', 'vram': None, 'meta': '{}'}


@pytest.fixture
def scorer(tmp_path, monkeypatch):
    script = tmp_path / 'gateway'
    script.write_text(FAKE.format(python=sys.executable))
    script.chmod(script.stat().st_mode | stat.S_IXUSR)
    stages = tmp_path / 'stages'
    stages.mkdir()

    def prepare(net, slug, name, profile=None):
        stage = stages / profile['flags'][0]
        stage.mkdir(exist_ok=True)
        return f"/plans/{'decline' if profile['flags'] == ['-O3'] else 'ok'}-{profile['flags'][0]}.json", stage

    monkeypatch.setattr(deep_judge_plan, 'prepare', prepare)
    monkeypatch.setattr('decompnet.app.compiler_flags.known', lambda net, toolchain, flags: None)
    monkeypatch.setattr('decompnet.app.deep_throughput.width', lambda maximum, slots: 4)
    made = native_profile_judge.Scorer(object(), 'game', 'f0', script)
    yield types.SimpleNamespace(scorer=made, script=script, stages=stages)
    made.close()


def batches(fake):
    log = fake.script.with_name(fake.script.name + '.batches')
    return log.read_text().splitlines() if log.exists() else []


def test_a_batch_of_pairs_is_judged_at_once_and_only_misses_are_kept(scorer):
    made = scorer.scorer
    made.prefetch(FN, [(A, 'int a;'), (B, 'int a;'), (C, 'int a;'), (A, 'broken'), (B, 'exact'), (B, 'int bb;')])
    assert batches(scorer) == ['deep-judge-batch --workers 4']  # one process for the whole list
    assert made.score(FN, A, 'int a;') == 6 and made.score(FN, B, 'int a;') == 6 and made.score(FN, B, 'int bb;') == 7
    # what is not a miss the gateway scored goes to the app's judge, as before: no answer from the prefetch, and none from the one-by-one
    # child either here (the stand-in has no --plan-per-line), so the scorer says None and the caller judges
    for profile, source in ((C, 'int a;'), (A, 'broken'), (B, 'exact'), (B, 'never asked')):
        assert (native_profile_judge._key(profile), source) not in made.ahead
    assert made.scored == 3


def test_pairs_already_judged_are_not_judged_again_and_a_plan_is_made_once(scorer, monkeypatch):
    made = scorer.scorer
    made.prefetch(FN, [(A, 'x'), (A, 'x'), (A, 'y')])
    made.prefetch(FN, [(A, 'x'), (A, 'z')])
    assert sorted(source for (_, source) in made.ahead) == ['x', 'y', 'z']
    assert len(batches(scorer)) == 2  # the second list had one new pair; the first list's duplicate was sent once
    assert sorted(path.name for path in scorer.stages.iterdir()) == ['-O1']


def test_a_gateway_without_the_batch_or_another_function_prefetches_nothing(scorer, monkeypatch):
    made = scorer.scorer
    made.prefetch({**FN, 'name': 'other'}, [(A, 'x')])
    assert made.ahead == {} and batches(scorer) == []
    monkeypatch.setitem(native_profile_judge._PROBED, str(scorer.script) + '#batch', False)
    made.prefetch(FN, [(A, 'x')])
    assert made.ahead == {} and batches(scorer) == []


def test_the_module_function_needs_an_open_session(scorer, monkeypatch):
    net = scorer.scorer.net
    native_profile_judge.prefetch(net, FN, [(A, 'x')])  # no session: nothing happens
    assert batches(scorer) == []
    token = native_profile_judge._CURRENT.set(scorer.scorer)
    try:
        native_profile_judge.prefetch(net, FN, [(A, 'x')])
        native_profile_judge.prefetch(object(), FN, [(A, 'y')])  # another network's call
    finally:
        native_profile_judge._CURRENT.reset(token)
    assert sorted(source for (_, source) in scorer.scorer.ahead) == ['x']


def test_scorer_routes_score_detailed_and_prefetch_through_shared_lane_server(tmp_path, monkeypatch):
    """When `rust_permuter.judge_server` is available, `Scorer` uses it in-process and spawns zero child processes."""
    from decompnet.app import rust_permuter

    stages = tmp_path / 'stages'
    stages.mkdir()

    def prepare(net, slug, name, profile=None):
        stage = stages / profile['flags'][0]
        stage.mkdir(exist_ok=True)
        return str(stage / 'plan.json'), stage

    class FakeLaneServer:
        def __init__(self):
            self.score_calls = []
            self.batch_calls = []
            self.evicted = []

        def judge_score(self, plan, source, *, detail=False, timeout=120.0):
            self.score_calls.append((plan, source, detail))
            if 'exact' in source:
                return {'result': 'scored', 'score': 0, 'exact': True}
            reply = {'result': 'scored', 'score': 12, 'exact': False}
            if detail:
                reply['rows'] = [['r', 'nop', 'nop']]
                reply['problems'] = ['p0']
            return reply

        def judge_batch(self, jobs, *, workers=4, timeout=300.0):
            self.batch_calls.append((jobs, workers))
            return [{'id': j['id'], 'result': 'scored', 'score': len(j['source']), 'exact': False} for j in jobs]

        def judge_evict(self, plans):
            self.evicted.extend(plans)

    fake_server = FakeLaneServer()
    monkeypatch.setattr(deep_judge_plan, 'prepare', prepare)
    monkeypatch.setattr('decompnet.app.compiler_flags.known', lambda net, toolchain, flags: None)
    monkeypatch.setattr('decompnet.app.deep_throughput.width', lambda maximum, slots: 4)
    monkeypatch.setattr(rust_permuter, 'judge_server', lambda exe=None: fake_server)
    monkeypatch.setattr(native_profile_judge, 'detail_supported', lambda exe: True)
    monkeypatch.setattr('subprocess.Popen', lambda *a, **k: pytest.fail('Scorer must not spawn subprocesses when judge_server is active'))

    made = native_profile_judge.Scorer(object(), 'game', 'f0', tmp_path / 'gateway')
    try:
        made.prefetch(FN, [(A, 'int a;'), (B, 'int bb;')])
        assert len(fake_server.batch_calls) == 1
        assert made.score(FN, A, 'int a;') == 6
        assert made.score(FN, A, 'int c;') == 12
        assert made.score(FN, A, 'exact') is None
        det = made.detailed(FN, B, 'int d;')
        assert det == {'score': 12, 'rows': [('r', 'nop', 'nop')], 'problems': ['p0']}
        assert len(fake_server.score_calls) == 3
        assert made.process is None
    finally:
        made.close()
    assert len(fake_server.evicted) == 2


# ---- the real gateway on the N64 demo ---------------------------------------------------------------------------------------

def test_every_miss_the_prefetch_keeps_is_the_score_the_apps_judge_gives(demo, monkeypatch):  # noqa: F811
    net, slug, symbols = demo
    from decompnet.app import deep_profile_sweep
    proj = net.project_row(slug)
    name, source = _function(net, slug, symbols, 'checksum_save')
    fn = net._function(name, slug)
    profiles = deep_profile_sweep.profiles(net, proj, fn) + [{'toolchain': 'gcc-2.7.2-kmc', 'flags': ['-G0', '-mips3', '-mgp32', '-mfp32', flag]}
                                                              for flag in ('-O1', '-O3', '-O0')]
    texts = [source, source.replace('(sum << 5) + sum', '(sum << 4) + sum'), source.replace('sum = 0x1234', 'sum = 0x4321'),
             'int broken( {', source + '\n__asm__("nop");\n']
    exe = _gateway()
    monkeypatch.setattr('decompnet.app.rust_permuter.program', lambda: exe)
    assert native_profile_judge.batch_supported(exe)
    made = native_profile_judge.Scorer(net, slug, name, exe)
    try:
        made.prefetch(fn, [(profile, text) for profile in profiles for text in texts])
        assert made.ahead  # the project's own compiler at least went native
        for (key, text), score in made.ahead.items():
            profile = next(p for p in profiles if native_profile_judge._key(p) == key)
            exact, diff, _ = net._judge_with(proj, fn, profile['toolchain'], list(profile['flags']), text)
            assert not exact and diff is not None and max(1, diff.score) == score, (key, text, score)
        assert made.score(fn, profiles[-3], texts[1]) == made.ahead[(native_profile_judge._key(profiles[-3]), texts[1])]
    finally:
        made.close()
