"""Drafts at the neighbours' optimisation level (app/neighbour_levels.py): the majority of the nearest matched
neighbours, the trigger's thresholds, the pass that judges and repairs a draft at that level and applies an exact one
for that function only, and the brief's line."""
import json
import sqlite3
from types import SimpleNamespace

import pytest

from decompnet.app import deep_profiles, draft_repairs, neighbour_levels, profile_attempts, profile_drafts

KMC = {'toolchain': 'gcc-2.7.2-kmc', 'flags': ['-G0', '-mips3', '-O2']}
AT_O1 = {'toolchain': 'gcc-2.7.2-kmc', 'flags': ['-G0', '-mips3', '-O1']}
SN = {'toolchain': 'sn-n64-281', 'flags': ['-O1']}


def neighbours(o1, o2=0, other=0):
    return [AT_O1] * o1 + [KMC] * o2 + [SN] * other


# --- the majority ------------------------------------------------------------------------------------------------------

def test_eleven_of_twelve_neighbours_at_another_level_is_a_finding_with_the_functions_own_flags_at_it():
    found = neighbour_levels.decide(KMC, neighbours(11, 1))
    assert found['level'] == '-O1' and (found['count'], found['of']) == (11, 12)
    assert found['profile'] == {'toolchain': 'gcc-2.7.2-kmc', 'flags': ['-G0', '-mips3', '-O1']}


@pytest.mark.parametrize('o1,o2,other,expected', [
    (5, 0, 7, None),     # under MIN_AGREE, whatever the share: other toolchains don't count
    (7, 5, 0, None),     # 7 of 12 is under two thirds
    (8, 4, 0, '-O1'),    # 8 of 12 is two thirds
    (6, 0, 6, '-O1'),    # 6 of the 6 built with its toolchain
    (0, 12, 0, None),    # its own level
])
def test_the_trigger_needs_enough_neighbours_and_a_clear_majority(o1, o2, other, expected):
    found = neighbour_levels.decide(KMC, neighbours(o1, o2, other))
    assert (found and found['level']) == (expected or None)


def test_a_custom_command_or_a_level_the_compiler_lacks_is_no_finding():
    assert neighbour_levels.decide(KMC, [{**AT_O1, 'cmd': 'x'}] * 12) is None
    assert neighbour_levels.decide(KMC, [{**KMC, 'flags': ['-O7']}] * 12) is None


def test_the_level_is_swapped_where_it_stands_or_added():
    assert neighbour_levels.with_level(['-O2', '-g'], '-O1') == ['-O1', '-g']
    assert neighbour_levels.with_level(['-G0'], '-O1') == ['-G0', '-O1']
    assert neighbour_levels.level('-O4,p -inline') == '-O4'


@pytest.mark.parametrize('score,expected', [(None, True), (40000, True), (neighbour_levels.FAR_SCORE, True), (300, False)])
def test_only_a_function_far_from_matching_is_looked_at(score, expected):
    assert neighbour_levels.far({'status': 'open', 'best_score': score}) is expected
    assert neighbour_levels.far({'status': 'matched', 'best_score': score}) is False


@pytest.mark.parametrize('score,insns,expected', [
    (1726, 120, True),     # the demo's draft saved at the project's level: under 5,000 but 14 per instruction
    (4999, 2000, False),   # under FAR_PER_INSN per instruction of a large function
    (10000, 2000, True),
    (0, 1, False),         # exact or near-exact, however small: never
    (neighbour_levels.NEAR_SCORE, 1, False),
])
def test_far_scales_with_the_functions_size(score, insns, expected):
    assert neighbour_levels.far({'status': 'open', 'best_score': score, 'n_insns': insns}) is expected


def test_neighbours_matched_under_the_default_without_a_profile_of_their_own_count_for_neither_level(monkeypatch):
    """In a demo N64 game four neighbours whose code comes out the same at either level matched under the default
    and pulled 8 of 12 at -O1 down to 7 of 11."""
    assert neighbour_levels.decide(KMC, [AT_O1] * 7 + [KMC] * 4) is None
    found = neighbour_levels.decide(KMC, [AT_O1] * 7 + [{**KMC, 'neutral': True}] * 4)
    assert found and (found['count'], found['of']) == (7, 7)
    assert neighbour_levels.decide(KMC, [AT_O1] * 5 + [{**KMC, 'neutral': True}] * 7) is None  # still MIN_AGREE
    cfg = {'compiler': KMC, 'function_compilers': {}, 'compiler_ranges': []}
    assert neighbour_levels.neutral(cfg, {'name': 'x', 'vram': 0x80000000, 'rom_offset': 0x1000})
    ranged = {**cfg, 'compiler_ranges': [{'start': 0x80000000, 'end': 0x80001000, **AT_O1}]}
    assert not neighbour_levels.neutral(ranged, {'name': 'x', 'vram': 0x80000000, 'rom_offset': 0x1000})


def test_the_nearest_matched_neighbours_are_counted_by_place(monkeypatch):
    rows = sqlite3.connect(':memory:')
    rows.row_factory = sqlite3.Row
    rows.execute('CREATE TABLE functions(id, project_id, name, vram, rom_offset, status, meta)')
    # 14 matched functions after it at -O1, 14 far before it at -O2: the 12 nearest are the ones after
    rows.executemany('INSERT INTO functions VALUES(?,1,?,?,?,?,NULL)', [
        *((n, f'b{n}', 0x80000000 + n * 4, n * 4, 'matched') for n in range(14)),
        (100, 'open', 0x80010000, 0x10000, 'open'),
        *((200 + n, f'a{n}', 0x80010004 + n * 4, 0x10004 + n * 4, 'matched') for n in range(14))])
    store = SimpleNamespace(all=lambda sql, *args: rows.execute(sql, args).fetchall())
    net = SimpleNamespace(project_store=lambda pid: store)
    monkeypatch.setattr('decompnet.project.compiler_for',
                        lambda cfg, vram, fn=None: KMC if fn is None or fn['name'] in ('open',) or fn['name'][0] == 'b'
                        else AT_O1)
    fn = {'id': 100, 'name': 'open', 'vram': 0x80010000, 'rom_offset': 0x10000}
    found = neighbour_levels.finding(net, {'id': 1}, {}, fn)
    assert found and found['level'] == '-O1' and (found['count'], found['of']) == (12, 12)


def test_the_level_is_offered_with_the_instruction_set_the_target_shows(monkeypatch):
    """An IDO function with an `ldc1` (MIPS II) under a `-mips1` default was advised `-O2 -mips1`, where nothing is exact."""
    own = {'toolchain': 'ido-5.3', 'flags': ['-O1', '-mips1', '-G', '0']}
    theirs = {'toolchain': 'ido-5.3', 'flags': ['-O2', '-mips1', '-G', '0']}
    monkeypatch.setattr(neighbour_levels, 'nearest', lambda net, proj, fn: [{'name': 'n', 'vram': 4}] * 8)
    monkeypatch.setattr(neighbour_levels, 'neutral', lambda cfg, other: False)
    monkeypatch.setattr('decompnet.project.compiler_for', lambda cfg, vram, fn=None: own if fn['name'] == 'open' else theirs)
    fn = {'name': 'open', 'vram': 0, 'target': bytes.fromhex('d42809e0' '46004021')}  # ldc1 $f8, 0x9E0($at)
    assert neighbour_levels.finding(None, {}, {}, fn)['profile']['flags'] == ['-O2', '-mips2', '-G', '0']
    plain = {**fn, 'target': bytes.fromhex('03e00008' '00000000')}  # jr $ra: nothing shows
    assert neighbour_levels.finding(None, {}, {}, plain)['profile']['flags'] == ['-O2', '-mips1', '-G', '0']


# --- the pass ----------------------------------------------------------------------------------------------------------

class Store:
    def __init__(self):
        self.trials = {}

    def one(self, sql, *args):
        found = self.trials.get((args[0], args[1]))
        return found and {'x': 1, 'feedback': json.dumps(found[1])}

    def all(self, sql, *args):
        return []

    def tx(self):
        trials = self.trials

        class Db:
            def __enter__(self_):
                return self_

            def __exit__(self_, *a):
                return False

            def execute(self_, sql, params=()):
                trials[params[0], params[1]] = (params[2], json.loads(params[4]))
        return Db()


FN = {'id': 7, 'name': 'func_80001000', 'status': 'open', 'vram': 0x80001000, 'size': 16, 'target': b'\0' * 16,
      'seed': 'D', 'seed_key': 'k', 'best_source': 'S', 'best_score': 40000, 'n_insns': 4, 'unit': 'u', 'meta': None,
      'project_id': 1, 'asm': ''}
PROJ = {'id': 1, 'slug': 'p', 'arch': 'mips', 'big_endian': 1}


def arrange(monkeypatch, scores, children):
    """No setting is reachable from `net` but the probe: a range or a default write would fail on it."""
    store, judged, kept = Store(), [], []
    net = SimpleNamespace(project_store=lambda pid: store, cfg=lambda proj: {'compiler': KMC},
                          _context=lambda pid, unit: {'header': ''},
                          permuter=SimpleNamespace(_hold=lambda agent, fn, **kw: True, _let_go=lambda agent, fn: None))
    monkeypatch.setattr(profile_drafts, '_ready', lambda toolchain: True)
    monkeypatch.setattr(profile_drafts, 'supported', lambda n, p: True)
    monkeypatch.setattr('decompnet.project.compiler_for', lambda cfg, vram, fn=None: KMC)
    monkeypatch.setattr(neighbour_levels, 'finding',
                        lambda net, proj, cfg, fn, own=None: neighbour_levels.decide(KMC, neighbours(11, 1)))
    monkeypatch.setattr(profile_drafts, 'texts', lambda n, p, fn: [('stored draft', 'D'), ('saved C', 'S')])
    monkeypatch.setattr(draft_repairs, 'variants', lambda source, *a, **kw: children.get(source, []))

    def probe(search, agent, proj, fn, source, profile, **kw):
        assert kw == {'scored': True, 'review_variants': False} and fn["id"] == FN["id"]
        search.check()
        search.tested += 1
        judged.append((profile['flags'][-1], source))
        return scores.get((profile['flags'][-1], source), 90000)
    monkeypatch.setattr(deep_profiles, 'probe', probe)
    monkeypatch.setattr(profile_attempts, 'kept', lambda n, fn: None)
    monkeypatch.setattr(profile_attempts, 'keep',
                        lambda n, p, fn, tc, flags, score, source: kept.append((flags[-1], score, source)))
    return net, store, judged, kept


def test_the_neighbours_level_is_judged_first_and_its_closest_draft_repaired_until_a_child_is_exact(monkeypatch):
    net, store, judged, kept = arrange(monkeypatch, {('-O1', 'D'): 9000, ('-O1', 'D2'): 400, ('-O1', 'D3'): 0},
                                       {'D': ['D1', 'D2'], 'D2': ['D3']})
    assert profile_drafts.run_one(net, None, PROJ, FN, []) == 'matched'
    assert judged == [('-O1', 'D'), ('-O1', 'S'), ('-O1', 'D1'), ('-O1', 'D2'), ('-O1', 'D3')]
    level = [f for (fid, sig), (outcome, f) in store.trials.items() if sig.startswith(neighbour_levels.SIGNATURE)]
    assert level == [{'score': 0, 'text': 'repaired stored draft', 'level': '-O1', 'count': 11, 'of': 12}]


def test_a_closer_draft_at_the_level_is_kept_and_remembered_for_the_brief(monkeypatch):
    net, store, judged, kept = arrange(monkeypatch, {('-O1', 'S'): 9000, ('-O1', 'S1'): 1200}, {'S': ['S1'], 'S1': []})
    assert profile_drafts.run_one(net, None, PROJ, FN, []) == 'tried'
    assert kept == [('-O1', 1200, 'S1')]
    found = neighbour_levels.decide(KMC, neighbours(11, 1))
    assert neighbour_levels.recalled(net, PROJ, FN, found)['score'] == 1200


def test_the_repairs_are_bounded(monkeypatch):
    many = {f'C{n}': [f'C{n + 1}'] for n in range(100)}
    scores = {('-O1', f'C{n}'): 10000 - n for n in range(100)}
    net, store, judged, kept = arrange(monkeypatch, {**scores, ('-O1', 'D'): 20000}, {'D': ['C0'], **many})
    profile_drafts.run_one(net, None, PROJ, FN, [])
    assert len([j for j in judged if j[1].startswith('C')]) <= neighbour_levels.REPAIR_ROUNDS


def test_a_function_close_to_matching_is_not_redrafted_at_the_neighbours_level(monkeypatch):
    net, store, judged, kept = arrange(monkeypatch, {}, {})
    assert profile_drafts.run_one(net, None, PROJ, {**FN, 'best_score': 300, 'n_insns': 400}, []) == 'tried'
    assert judged == [('-O1', 'D'), ('-O1', 'S')]  # the plain drafts only: nothing closer there, so no repairs


def test_a_function_not_far_from_matching_is_repaired_at_the_level_once_a_plain_draft_there_beats_its_best(monkeypatch):
    """The two functions that sat open for 1,000+ attempts at -O2: their -O1 draft was judged as a neighbour's profile
    and kept as a closer attempt, but `wanted` needs a remembered score, so nothing repaired it or applied the level."""
    net, store, judged, kept = arrange(monkeypatch, {('-O1', 'D'): 370, ('-O1', 'D1'): 0}, {'D': ['D1']})
    fn = {**FN, 'best_score': 2000, 'n_insns': 1000}
    assert profile_drafts.run_one(net, None, PROJ, fn, [{**AT_O1, 'matched': 9}]) == 'matched'
    assert ('-O1', 'D1') in judged


def test_a_function_whose_draft_at_the_level_already_beats_its_best_is_repaired_on_from_the_kept_attempt(monkeypatch):
    """2,000 over 1,000 instructions is not far, but a draft at -O1 scored 370 before: the repairs go on from that
    kept attempt."""
    net, store, judged, kept = arrange(monkeypatch, {('-O1', 'K'): 370, ('-O1', 'K1'): 0}, {'K': ['K1']})
    fn = {**FN, 'best_score': 2000, 'n_insns': 1000}
    neighbour_levels.remember(net, PROJ, fn, neighbour_levels.decide(KMC, neighbours(11, 1)), 370, 'fresh draft')
    monkeypatch.setattr(profile_attempts, 'kept', lambda n, f: {'score': 370, 'toolchain': AT_O1['toolchain'],
                                                                'flags': AT_O1['flags'], 'source': 'K'})
    assert profile_drafts.run_one(net, None, PROJ, fn, []) == 'matched'
    assert ('-O1', 'K1') in judged


def test_a_near_exact_function_is_never_redrafted_at_the_level_even_when_a_draft_there_beat_it(monkeypatch):
    net, store, judged, kept = arrange(monkeypatch, {}, {})
    fn = {**FN, 'best_score': 0}
    neighbour_levels.remember(net, PROJ, fn, neighbour_levels.decide(KMC, neighbours(11, 1)), 0, 'fresh draft')
    assert neighbour_levels.wanted(net, PROJ, {}, fn) is None
    assert neighbour_levels.wanted(net, PROJ, {}, {**FN, 'best_score': neighbour_levels.NEAR_SCORE}) is None


# --- the brief ---------------------------------------------------------------------------------------------------------

def test_the_brief_says_which_level_the_neighbours_use_and_what_a_draft_there_scores(monkeypatch):
    net, store, judged, kept = arrange(monkeypatch, {}, {})
    monkeypatch.setattr('decompnet.app.profile_detection.supported', lambda n, p: True)
    assert any('no draft has been judged at -O1 yet' in line for line in neighbour_levels.brief_lines(net, PROJ, FN))
    found = neighbour_levels.decide(KMC, neighbours(11, 1))
    neighbour_levels.remember(net, PROJ, FN, found, 1234, 'fresh draft')
    text = '\n'.join(neighbour_levels.brief_lines(net, PROJ, FN))
    assert '### Neighbours use -O1' in text and '11 of its 12 nearest' in text and 'scores 1234' in text
    assert 'flags="-G0 -mips3 -O1"' in text and 'for this function only' in text
    assert neighbour_levels.brief_lines(net, PROJ, {**FN, 'status': 'matched'}) == []


def test_get_functions_summary_names_the_neighbours_level_and_its_score(monkeypatch):
    """get_function's default section is its one-line summary: an agent that read only that never learnt that the
    neighbours use another level."""
    net, store, judged, kept = arrange(monkeypatch, {}, {})
    monkeypatch.setattr('decompnet.app.profile_detection.supported', lambda n, p: True)
    assert 'no draft judged there yet' in neighbour_levels.hint(net, PROJ, FN)
    neighbour_levels.remember(net, PROJ, FN, neighbour_levels.decide(KMC, neighbours(11, 1)), 370, 'fresh draft')
    assert neighbour_levels.hint(net, PROJ, FN).startswith('11 of its 12 nearest matched neighbours use -O1')
    assert 'scores 370' in neighbour_levels.hint(net, PROJ, FN)
    assert neighbour_levels.hint(net, PROJ, {**FN, 'status': 'matched'}) == ''
    from decompnet.app import agent_tokens
    net.project_row = lambda slug, sync=True: PROJ
    net._function = lambda name, slug: FN
    monkeypatch.setattr('decompnet.app.stub_candidates.hint', lambda *a: '')
    monkeypatch.setattr('decompnet.app.profile_attempts.hint', lambda *a: '')
    assert 'nearest matched neighbours use -O1' in agent_tokens.function_view(net, None, 'p', FN['name'])
