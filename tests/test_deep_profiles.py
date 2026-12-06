"""Ranked profile selection, profile-scoped caching and guarded exact promotion."""
from types import SimpleNamespace

import pytest

from decompnet.app import deep_cache, deep_permuter, deep_profiles
from decompnet.network import NetworkError
from tests.test_deep_permuter import Log, setup
from tests.test_permute import AGENT

needs_cache = pytest.mark.skipif(not deep_cache.available(), reason='the deep search cache needs the built gateway')


def cache_rows(net, fn):
    """The function's trials in the deep search cache: [(signature, outcome, feedback)]."""
    cache = deep_cache.for_store(net.project_store(fn['project_id']))
    cache.flush()
    misses = cache.misses(fn['id'])
    stored = cache.get(fn['id'], [key for key, _, _ in misses])
    return sorted((key, *stored[key]) for key, _, _ in misses)


def test_default_first_then_matched_usage_unique_and_stable():
    net = SimpleNamespace(cfg=lambda p:{'compiler':{'toolchain':'default','flags':['-O2']}},
        compiler_profile_usage=lambda p:[
            {'toolchain':'default','flags':['-O2'],'matched':10},
            {'toolchain':'b','flags':['-O2'],'matched':50},
            {'toolchain':'a','flags':['-O1'],'matched':2},
            {'toolchain':'unused','flags':[],'matched':0},
            {'toolchain':'b','flags':['-O2'],'matched':50}])
    assert deep_profiles.selected(net, {}, 1) == [{'toolchain':'default','flags':['-O2']}]
    assert [p['toolchain'] for p in deep_profiles.selected(net, {}, 16)] == ['default','b','a']
    assert [p['toolchain'] for p in deep_profiles.selected(net, {}, 2)] == ['default','b']


def test_own_settings_first_then_the_default_as_a_probe():
    # An N64 function with its own -fno-schedule-insns: with the default alone, nothing was ever scored.
    cfg = {'compiler':{'toolchain':'default','flags':['-O2']},
           'function_compilers':{'10:2147483904':{'vram':0x80000100,'function':'f','toolchain':'default',
                                                  'flags':['-O2','-fno-schedule-insns']}}}
    net = SimpleNamespace(cfg=lambda p:cfg, compiler_profile_usage=lambda p:[
        {'toolchain':'b','flags':['-O2'],'matched':50}])
    fn = {'name':'f','vram':0x80000100,'rom_offset':10}
    own = {'toolchain':'default','flags':['-O2','-fno-schedule-insns']}
    default = {'toolchain':'default','flags':['-O2']}
    assert deep_profiles.selected(net, {}, 1, fn) == [own, default]
    assert deep_profiles.selected(net, {}, 3, fn) == [own, default, {'toolchain':'b','flags':['-O2']}]
    # a function on the project's settings: as before
    assert deep_profiles.selected(net, {}, 1, {**fn, 'rom_offset':11, 'vram':0x80000200}) == [default]


def test_cached_compile_failure_is_not_compiled_again(monkeypatch):
    net = setup(monkeypatch)
    calls = []
    net._judge_with = lambda *args:(calls.append(1) or (False, None, 'parse error'))
    fn = net.function(); proj = net.project_row('game')
    search = deep_permuter.Search(net, 1, 20, Log(), fn)
    profile = {'toolchain':'one','flags':['-O2']}
    assert deep_profiles.probe(search, AGENT, proj, fn, 'broken', profile) is None
    assert deep_profiles.probe(search, AGENT, proj, fn, 'broken', profile) is None
    assert len(calls) == 1 and search.tested == 1 and search.skipped == 1


def test_an_ido_probe_judges_the_text_ido_can_build(monkeypatch):
    # m2c's `void *` byte cursor is arithmetic IDO refuses: the probe judges (and would save) the `char *` text
    net = setup(monkeypatch)
    seen = []
    net._judge_with = lambda proj, fn, toolchain, flags, source:(seen.append((toolchain, source)) or (False, None, 'x'))
    fn = net.function(); proj = net.project_row('game')
    search = deep_permuter.Search(net, 1, 20, Log(), fn)
    draft = 'int f(void *a) {\n    void *cursor;\n    cursor = a;\n    cursor += 7;\n    return 0;\n}\n'
    deep_profiles.probe(search, AGENT, proj, fn, draft, {'toolchain':'ido-7.1','flags':['-O2']})
    deep_profiles.probe(search, AGENT, proj, fn, draft, {'toolchain':'gcc-2.7.2-kmc','flags':['-O2']})
    assert [t for t, _ in seen] == ['ido-7.1', 'gcc-2.7.2-kmc']
    assert '    char *cursor;' in seen[0][1] and seen[1][1] == draft


@pytest.mark.parametrize('value', [True, 0, -1, 17, '2', 2.5])
def test_invalid_counts(value):
    with pytest.raises(NetworkError):deep_profiles.validate(value)


def test_probe_cache_is_profile_specific_and_near_miss_does_not_replace_best(monkeypatch):
    net = setup(monkeypatch)
    calls = []
    net._judge_with = lambda *args:(calls.append(args[2:4]) or (False, SimpleNamespace(score=1), ''))
    fn = net.function(); proj = net.project_row('game')
    search = deep_permuter.Search(net, 1, 20, Log(), fn)
    profile = {'toolchain':'one','flags':['-O2']}
    original = (fn['best_score'], fn['best_source'])
    assert deep_profiles.probe(search, AGENT, proj, fn, 'candidate', profile) is None
    assert deep_profiles.probe(search, AGENT, proj, fn, 'candidate', profile) is None
    deep_profiles.probe(search, AGENT, proj, fn, 'candidate', {**profile,'flags':['-O1']})
    assert len(calls) == 2 and search.tested == 2 and search.skipped == 1
    current = net.function()
    assert (current['best_score'], current['best_source']) == original


def test_exact_uses_guarded_suggestion_and_reserves_verification_budget(monkeypatch):
    net = setup(monkeypatch)
    net._judge_with = lambda *args:(True, SimpleNamespace(score=0), '')
    suggestions = []
    def suggest(*args, **kwargs):
        suggestions.append(kwargs)
        with net.store.tx() as db:db.execute("UPDATE functions SET status='matched'")
    net.suggest = suggest
    fn = net.function(); proj = net.project_row('game')
    search = deep_permuter.Search(net, 1, 3, Log(), fn)
    profile = {'toolchain':'one','flags':['-O2']}
    assert deep_profiles.probe(search, AGENT, proj, fn, 'exact C', profile) == 0
    assert search.tested == 3
    assert suggestions[0]['source'] == 'exact C' and suggestions[0]['compiler'] == 'one'


@needs_cache
def test_insufficient_budget_retains_exact_evidence_without_applying(monkeypatch):
    net = setup(monkeypatch)
    net._judge_with = lambda *args:(True, SimpleNamespace(score=0), '')
    net.suggest = lambda *args, **kwargs:pytest.fail('no verification budget')
    fn = net.function(); proj = net.project_row('game')
    search = deep_permuter.Search(net, 1, 1, Log(), fn)
    # (the rest of the allowance can't reverify it either: the pass ends, saying what it found)
    with pytest.raises(deep_permuter.SearchLimit, match='Exact match found with one -O2; run the pass again'):
        deep_profiles.probe(search, AGENT, proj, fn, 'exact C', {'toolchain':'one','flags':['-O2']})
    import hashlib

    from decompnet.app import agent_tokens
    scope = agent_tokens.target_scope(net, {**dict(fn), 'best_source': 'exact C'}, '')
    key = 'deep-profile-v1:'+hashlib.sha256(repr((scope, 'exact C', {'toolchain':'one','flags':['-O2']})).encode()).hexdigest()
    cache = deep_cache.for_store(net.project_store(fn['project_id']))
    cache.flush()
    outcome, feedback = cache.get(fn['id'], [key])[key]
    assert outcome == 'exact' and 'exact C' in feedback
    # the exact bundle itself is the project's evidence, kept in its database
    assert 'exact C' in net.store.one("SELECT feedback FROM reuse_trials WHERE signature LIKE 'local-source-deep-profile-v1:%'")['feedback']


def test_exact_pair_waiting_for_approval_ends_the_pass_instead_of_counting_a_failure(monkeypatch):
    # An N64 function: its exact pair became an open suggestion (automatic compiler changes off), the probe said
    # "no score", and the pass ran 10,000 more variants to report "0 improvements".
    net = setup(monkeypatch)
    net._judge_with = lambda *args:(True, SimpleNamespace(score=0), '')
    suggestions = []
    net.suggest = lambda *args, **kwargs:(suggestions.append(kwargs) or
                                          'Suggested function-only compiler bundle; automatic compiler changes are off.')
    fn = net.function(); proj = net.project_row('game')
    log = Log()
    search = deep_permuter.Search(net, 1, 20, log, fn)
    with pytest.raises(deep_permuter.SearchLimit, match='waits for your approval as a compiler suggestion'):
        deep_profiles.probe(search, AGENT, proj, fn, 'exact C', {'toolchain':'one','flags':['-O2']})
    assert len(suggestions) == 1 and net.function()['status'] == 'open'
    assert any('automatic compiler changes are off' in line for line in log.lines)


def test_each_selected_profile_visited_in_order_and_stops_at_exact(monkeypatch):
    net = setup(monkeypatch); fn = net.function(); proj = net.project_row('game')
    search = deep_permuter.Search(net, 1, 20, Log(), fn)
    search.compiler_profiles = [{'toolchain':'other','flags':[]}, {'toolchain':'third','flags':[]}]
    calls = []
    def probe(search, agent, proj, fn, source, profile):
        calls.append(profile['toolchain']);return 0 if profile['toolchain']=='third' else None
    monkeypatch.setattr(deep_profiles, 'probe', probe)
    assert search._score(AGENT, proj, fn, 'candidate', 40, None) == 0
    assert calls == ['other','third']


def test_extra_profiles_cannot_overrun_compile_limit(monkeypatch):
    net = setup(monkeypatch)
    calls = []
    net._judge_with = lambda *args:(calls.append(args[2]) or (False, SimpleNamespace(score=2), ''))
    fn = net.function(); proj = net.project_row('game')
    search = deep_permuter.Search(net, 1, 1, Log(), fn)
    search.compiler_profiles = [{'toolchain':'one','flags':[]}, {'toolchain':'two','flags':[]}]
    with pytest.raises(deep_permuter.SearchLimit):
        search._score(AGENT, proj, fn, 'candidate', 40, None)
    assert calls == ['one'] and search.tested == 1


def test_confirmed_alternate_profile_match_updates_progress_once(monkeypatch):
    net=setup(monkeypatch);fn=net.function();proj=net.project_row('game');log=Log()
    search=deep_permuter.Search(net,1,20,log,fn)
    search.compiler_profiles=[{'toolchain':'other','flags':[]}]
    search.winner_diff=([('r','old target','old candidate')],'old profile')
    def probe(*args):
        with net.store.tx() as db:db.execute("UPDATE functions SET status='matched',best_score=0")
        return 0
    monkeypatch.setattr(deep_profiles,'probe',probe)
    assert search._score(AGENT,proj,fn,'exact source',40,None)==0
    assert search.best==0 and search.improvements==1
    assert search.winner_diff is None
    assert log.updates[-1]['best_percent']==100
    assert log.updates[-1]['last_score']==0 and log.updates[-1]['last_outcome']=='matched'
    assert search._score(AGENT,proj,fn,'exact source',40,None)==0
    assert search.improvements==1


@pytest.mark.parametrize('accepted',[False,True])
def test_room_exact_profile_requires_host_acceptance_and_preserves_packet(monkeypatch,accepted):
    import json

    from decompnet.app import room_matches
    net=setup(monkeypatch);fn=net.function();proj=net.project_row('game')
    net._judge_with=lambda *args:(True,SimpleNamespace(score=0),'')
    sync=[];requests=[]
    def request(method,path,data):
        requests.append(data)
        return {'matched':accepted,'pending':not accepted,'reason':'Host needs compiler installed'}
    link=SimpleNamespace(net=net,slug='game',url='http://host',room='room',_req=request,sync=lambda:sync.append(True))
    monkeypatch.setattr(net,'links',{'game':link})
    monkeypatch.setattr(room_matches,'packet',lambda *args:{'compiler':{'toolchain':'old','flags':[]},'target_sha256':'target','source_sha256':'source','header':'old'})
    search=deep_permuter.Search(net,1,1,Log(),fn)
    profile={'toolchain':'other','flags':['-O2']}
    before=net.project_row('game')['config']
    if accepted:assert deep_profiles.probe(search,AGENT,proj,fn,'exact C',profile)==0
    else:
        with pytest.raises(deep_permuter.SearchLimit,match='awaiting host verification'):
            deep_profiles.probe(search,AGENT,proj,fn,'exact C',profile)
    assert requests[0]['evidence']['compiler']==profile
    assert requests[0]['evidence']['header']==net._context(proj['id'],fn['unit'])['header']
    saved=net.store.one("SELECT value FROM settings WHERE key LIKE 'room-match:%'")
    assert json.loads(saved['value'])['status']==('accepted' if accepted else 'pending')
    assert sync==([True] if accepted else [])
    assert net.function()['status']=='open' and net.project_row('game')['config']==before
    assert search.tested==1  # host checks do not consume local compilation slots


def test_room_search_tests_alternate_profiles_instead_of_skipping_them(monkeypatch):
    net=setup(monkeypatch);fn=net.function();proj=net.project_row('game')
    monkeypatch.setattr(net,'links',{'game':object()})
    search=deep_permuter.Search(net,1,20,Log(),fn)
    search.compiler_profiles=[{'toolchain':'other','flags':[]}]
    seen=[]
    monkeypatch.setattr(deep_profiles,'probe',lambda *args:seen.append(args[-1]) or 0)
    assert search._score(AGENT,proj,fn,'candidate',40,None)==0
    assert seen==search.compiler_profiles


def test_offline_alternate_profile_is_durable_and_not_a_review_error(monkeypatch):
    from decompnet.app import room_matches
    net=setup(monkeypatch);fn=net.function();proj=net.project_row('game')
    net._judge_with=lambda *args:(True,SimpleNamespace(score=0),'')
    link=SimpleNamespace(net=net,slug='game',url='http://host',room='room',error="can't reach the host (ReadTimeout)")
    monkeypatch.setattr(net,'links',{'game':link})
    monkeypatch.setattr(room_matches,'packet',lambda *args:{'header':''})
    search=deep_permuter.Search(net,1,1,Log(),fn)
    with pytest.raises(deep_permuter.SearchLimit,match='Host unavailable'):
        deep_profiles.probe(search,AGENT,proj,fn,'exact C',{'toolchain':'other','flags':['-O2']})
    saved=room_matches.pending(net,'game','client')[0]
    assert saved['source']=='exact C' and saved['evidence']['compiler']['toolchain']=='other'


def test_a_miss_queued_in_the_same_batch_keeps_its_score(monkeypatch):
    # The Deep Permuter's profile sweep and the profile probe run in one buffered batch: the probe asking for a pair the
    # sweep has just judged found only its queued outcome, so a scored probe returned None (816 of 837 neighbour
    # probes of one game were recorded without a score).
    from decompnet.app import trial_bookkeeping
    net = setup(monkeypatch)
    calls = []
    net._judge_with = lambda *args:(calls.append(1) or (False, SimpleNamespace(score=37), ''))
    fn = net.function(); proj = net.project_row('game')
    search = deep_permuter.Search(net, 1, 20, Log(), fn)
    profile = {'toolchain':'one','flags':['-O1']}
    with trial_bookkeeping.scope():
        assert deep_profiles.probe(search, AGENT, proj, fn, 'candidate', profile, scored=True) == 37
        assert deep_profiles.probe(search, AGENT, proj, fn, 'candidate', profile, scored=True) == 37
    assert deep_profiles.probe(search, AGENT, proj, fn, 'candidate', profile, scored=True) == 37
    assert len(calls) == 1


class _NativeScorer:
    """A native_profile_judge.Scorer stand-in: what the gateway would say for each (profile, source)."""

    def __init__(self, net, name, answers):
        self.net, self.name, self.answers, self.asked = net, name, answers, []

    def score(self, fn, profile, source):
        self.asked.append((profile['toolchain'], source))
        return self.answers.get(profile['toolchain'])


def _probe_records(monkeypatch, native):
    """(the probe's results, its reuse_trials rows, _judge_with calls) for three profiles, judged with `native` scores or not."""
    from decompnet.app import native_profile_judge
    net = setup(monkeypatch)
    calls = []

    def judge(proj, fn, toolchain, flags, source):
        calls.append(toolchain)
        return {'miss': (False, SimpleNamespace(score=7), ''), 'broken': (False, None, 'error')}[toolchain]
    net._judge_with = judge
    fn = net.function(); proj = net.project_row('game')
    search = deep_permuter.Search(net, 1, 20, Log(), fn)
    profiles = [{'toolchain':'miss','flags':['-O2']}, {'toolchain':'broken','flags':['-O2']}]
    token = native_profile_judge._CURRENT.set(_NativeScorer(net, fn['name'], {'miss': 7}) if native else None)
    try:
        scores = [deep_profiles.probe(search, AGENT, proj, fn, 'C', p, scored=True) for p in profiles]
    finally:
        native_profile_judge._CURRENT.reset(token)
    search.flush_recipes()
    rows = cache_rows(net, fn)
    return scores, rows, calls, search.tested


@needs_cache
def test_a_native_miss_score_stands_for_the_apps_judge_and_records_the_same(monkeypatch):
    """When the Rust search takes the function, the profile checks' misses are scored natively: the same scores, records and
    compile counts as the app's judge, and only what the native judge cannot call a miss (here, a compile failure) is judged by the app."""
    python = _probe_records(monkeypatch, native=False)
    native = _probe_records(monkeypatch, native=True)
    assert python[2] == ['miss', 'broken'] and native[2] == ['broken']
    assert python[0] == native[0] == [7, None]
    assert python[1] == native[1] and python[3] == native[3] == 2


def test_a_native_exact_is_judged_and_applied_by_the_apps_judge(monkeypatch):
    from decompnet.app import native_profile_judge
    net = setup(monkeypatch)
    calls = []
    net._judge_with = lambda *args:(calls.append(1) or (True, SimpleNamespace(score=0), ''))
    def suggest(*args, **kwargs):
        with net.store.tx() as db:db.execute("UPDATE functions SET status='matched'")
    net.suggest = suggest
    fn = net.function(); proj = net.project_row('game')
    search = deep_permuter.Search(net, 1, 20, Log(), fn)
    # the scorer returns None for anything not a miss (exact included): the app's judge decides it, as before
    token = native_profile_judge._CURRENT.set(_NativeScorer(net, fn['name'], {}))
    try:
        assert deep_profiles.probe(search, AGENT, proj, fn, 'exact C', {'toolchain':'one','flags':['-O2']}) == 0
    finally:
        native_profile_judge._CURRENT.reset(token)
    assert calls == [1]
