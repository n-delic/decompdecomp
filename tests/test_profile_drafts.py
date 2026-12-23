"""Drafts under other profiles (app/profile_drafts.py): which profiles an open function's drafts and saved C are judged
under, the bounded and durable pass over one function, the drafter running it over every open function, and the N64
demo game with its real compiler."""
import json
import sqlite3
import struct
import threading
import time
from types import SimpleNamespace

import pytest

from decompnet.app import (
    deep_permuter,
    deep_profiles,
    draft_repairs,
    drafts,
    neighbour_levels,
    profile_attempts,
    profile_drafts,
)
from decompnet.app.engine.compilers import CompilerMixin

SN = {'toolchain': 'sn-n64-281', 'flags': '-G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64'.split()}
KMC = {'toolchain': 'gcc-2.7.2-kmc', 'flags': ['-G0', '-mips3', '-O2']}
LWC1 = lambda reg: (0x31 << 26) | (1 << 21) | (reg << 16)  # noqa: E731  lwc1 $fN, 0($at)
ADD_S = lambda fd, fs, ft: (0x11 << 26) | (16 << 21) | (ft << 16) | (fs << 11) | (fd << 6)  # noqa: E731
EVEN_FLOATS = struct.pack('>4I', LWC1(2), LWC1(4), ADD_S(0, 2, 4), 0x03E00008)  # a target that only uses even floats


@pytest.fixture(autouse=True)
def installed(monkeypatch):
    monkeypatch.setattr(profile_drafts, '_ready', lambda toolchain: True)


def used(*profiles):
    return [{**p, 'matched': n} for p, n in profiles]


def keys(plan):
    return [(p['toolchain'], ' '.join(p['flags'])) for p in plan]


# --- the plan ---------------------------------------------------------------------------------------------------------

def test_the_profiles_matched_functions_use_are_planned_most_used_first_and_never_the_functions_own():
    other = {'toolchain': 'sn-n64-281', 'flags': ['-O1']}
    plan = profile_drafts.plan('mips', KMC, used((KMC, 300), (SN, 40), (other, 2)), b'')
    assert keys(plan) == [('sn-n64-281', ' '.join(SN['flags'])), ('sn-n64-281', '-O1')]


def test_a_target_with_only_even_float_registers_adds_mfp32_to_a_used_mfp64_profile():
    plan = profile_drafts.plan('mips', KMC, used((SN, 40)), EVEN_FLOATS)
    flipped = [f if f != '-mfp64' else '-mfp32' for f in SN['flags']]
    assert keys(plan) == [('sn-n64-281', ' '.join(SN['flags'])), ('sn-n64-281', ' '.join(flipped))]


def test_the_functions_own_mfp64_profile_gets_its_mfp32_variant_too():
    plan = profile_drafts.plan('mips', SN, [], EVEN_FLOATS)
    assert keys(plan) == [('sn-n64-281', ' '.join(f if f != '-mfp64' else '-mfp32' for f in SN['flags']))]


@pytest.mark.parametrize('arch,profile', [('mips', KMC), ('mips', {'toolchain': 'ido-7.1', 'flags': ['-mfp64']}),
                                          ('x86', SN)])
def test_no_float_variant_without_an_mfp_flag_on_mips_gcc(arch, profile):
    assert profile_drafts.plan(arch, profile, [], EVEN_FLOATS) == []


def test_a_target_without_float_code_gets_no_float_variant():
    assert keys(profile_drafts.plan('mips', KMC, used((SN, 40)), struct.pack('>I', 0x03E00008))) == [
        ('sn-n64-281', ' '.join(SN['flags']))]


def test_the_plan_is_bounded():
    many = used(*(({'toolchain': 't', 'flags': [f'-O{n}']}, 10 - n) for n in range(8)))
    assert len(profile_drafts.plan('mips', KMC, many, b'')) == profile_drafts.MAX_USED


def test_the_comparisons_lead_is_judged_first_though_the_most_used_leave_it_out():
    rare = {'toolchain': 'gcc-2.7.2-kmc', 'flags': ['-G0', '-mips3', '-O1']}
    many = used(*(({'toolchain': 'ido-7.1', 'flags': [f'-O{n}']}, 100 - n) for n in range(6)))
    lead = {'profile': rare, 'before': 55.0, 'best': 81.5, 'gain': 26.5}
    plan = profile_drafts.plan('mips', KMC, many, b'', lead=lead)
    assert keys(plan)[0] == ('gcc-2.7.2-kmc', '-G0 -mips3 -O1') and len(plan) == profile_drafts.MAX_USED + 1
    assert plan[0]['why'] == 'the compiler comparison scored its C 81.5% under it, 55.0% under its own settings'
    # (one the plan has anyway is not judged twice, and the function's own profile never)
    assert len(profile_drafts.plan('mips', KMC, many, b'', lead={**lead, 'profile': many[0]})) == profile_drafts.MAX_USED
    assert profile_drafts.plan('mips', KMC, [], b'', lead={**lead, 'profile': KMC}) == []


def test_a_toolchain_that_is_not_installed_is_not_used(monkeypatch):
    net = SimpleNamespace(compiler_profile_usage=lambda proj: [{**SN, 'functions': 5, 'matched': 3},
                                                              {**KMC, 'functions': 9, 'matched': 0}])
    monkeypatch.setattr(profile_drafts, '_ready', lambda toolchain: toolchain != 'sn-n64-281')
    assert profile_drafts.used_profiles(net, {}) == []


def test_a_rare_profile_of_a_matched_neighbour_is_planned_though_the_most_used_leave_it_out(monkeypatch):
    """A file built its own way: its two matched functions are far below the project's four most used profiles."""
    rare = {'toolchain': 't', 'flags': ['-rare']}
    common = [({'toolchain': 't', 'flags': [f'-O{n}']}, 100 - n) for n in range(4)]
    everyone = used(*common, (rare, 2))
    rows = sqlite3.connect(':memory:')
    rows.row_factory = sqlite3.Row
    rows.execute('CREATE TABLE functions(project_id, name, vram, rom_offset, status)')
    rows.executemany('INSERT INTO functions VALUES(1,?,?,?,?)', [
        ('far', 0x80001000, 0x1000, 'matched'), ('mid', 0x80001100, 0x1100, 'matched'),
        ('near', 0x80001200, 0x1200, 'matched'), ('open', 0x80001300, 0x1300, 'open'),
        ('next', 0x80001400, 0x1400, 'open'), ('after', 0x80001500, 0x1500, 'matched')])
    store = SimpleNamespace(all=lambda sql, *args: rows.execute(sql, args).fetchall())
    net = SimpleNamespace(project_store=lambda pid: store)
    monkeypatch.setattr('decompnet.project.compiler_for', lambda cfg, vram, fn=None: {
        'far': rare, 'mid': common[0][0], 'near': common[0][0], 'after': common[1][0]}[fn['name']])
    fn = {'rom_offset': 0x1300, 'vram': 0x80001300}
    assert 'rare' not in str(profile_drafts.neighbour_profiles(net, PROJ, {}, fn, everyone)), 'three functions away'
    monkeypatch.setattr('decompnet.project.compiler_for', lambda cfg, vram, fn=None: {
        'far': common[0][0], 'mid': rare, 'near': common[0][0], 'after': common[1][0]}[fn['name']])
    near = profile_drafts.neighbour_profiles(net, PROJ, {}, fn, everyone)
    assert keys(near) == [('t', '-O0'), ('t', '-O1'), ('t', '-rare')]
    plan = profile_drafts.plan('mips', KMC, everyone, b'', near=near)
    assert keys(plan) == [('t', '-O0'), ('t', '-O1'), ('t', '-O2'), ('t', '-O3'), ('t', '-rare')]


# --- one function's pass ----------------------------------------------------------------------------------------------

class Store:
    def __init__(self):
        self.trials = {}

    def one(self, sql, *args):
        return {'x': 1} if (args[0], args[1]) in self.trials else None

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
      'seed': '/* draft */ int f(void) { return 1; }', 'seed_key': 'k', 'best_source': 'int f(void) { return 2; }',
      'best_score': 300, 'n_insns': 4, 'unit': 'u', 'meta': None, 'project_id': 1}
PROJ = {'id': 1, 'slug': 'p', 'arch': 'mips', 'big_endian': 1}


def arrange(monkeypatch, scores, *, hold=True, children=None, prior=None):
    """A function under KMC with SN used by matched functions; `scores[(flags, text)]` is each pair's verdict,
    `children[text]` its repairs and `prior` the attempt kept under another profile."""
    store, held, judged, kept = Store(), [], [], []
    monkeypatch.setattr(draft_repairs, 'variants', lambda source, *a, **kw: (children or {}).get(source, []))
    monkeypatch.setattr(profile_attempts, 'kept', lambda n, fn: prior)
    net = SimpleNamespace(project_store=lambda pid: store, cfg=lambda proj: {'compiler': KMC},
                          permuter=SimpleNamespace(_hold=lambda agent, fn, **kw: held.append('hold') or hold,
                                                   _let_go=lambda agent, fn: held.append('let go')))
    monkeypatch.setattr(profile_drafts, 'supported', lambda n, p: True)
    monkeypatch.setattr('decompnet.project.compiler_for', lambda cfg, vram, fn=None: KMC)
    monkeypatch.setattr(profile_drafts, 'texts', lambda n, p, fn: [('stored draft', 'D'), ('fresh draft', 'F'),
                                                                   ('saved C', 'S')])

    def probe(search, agent, proj, fn, source, profile, **kw):
        assert kw == {'scored': True, 'review_variants': False}
        search.check()
        search.tested += 1
        judged.append((profile['flags'][-1], source))
        verdict = scores.get((profile['flags'][-1], source), 500)
        if isinstance(verdict, Exception):
            raise verdict
        return verdict
    monkeypatch.setattr(deep_profiles, 'probe', probe)
    monkeypatch.setattr(profile_attempts, 'keep', lambda n, p, fn, tc, flags, score, source: kept.append((score, source)))
    return net, store, held, judged, kept


NOSR = {'toolchain': 'sn-n64-281', 'flags': [*SN['flags'], '-fno-strength-reduce']}


def test_an_attempt_kept_as_exact_under_another_profile_is_applied_first(monkeypatch):
    """try_compiler kept an exact pair that nobody suggested: the pass rechecks and applies it before any draft."""
    net, store, held, judged, kept = arrange(monkeypatch, {('-fno-strength-reduce', 'K'): 0},
                                             prior={'score': 0, 'source': 'K', **NOSR})
    assert profile_drafts.run_one(net, None, PROJ, FN, used((SN, 40))) == 'matched'
    assert judged == [('-fno-strength-reduce', 'K')] and held == ['hold', 'let go']
    (outcome, feedback), = store.trials.values()
    assert outcome == 'matched' and feedback['best']['text'] == 'kept attempt'


def test_a_kept_exact_attempt_under_the_functions_own_profile_is_not_judged_first(monkeypatch):
    net, store, held, judged, kept = arrange(monkeypatch, {}, prior={'score': 0, 'source': 'K', **KMC})
    assert profile_drafts.run_one(net, None, PROJ, FN, used((SN, 40))) == 'tried'
    assert all(source != 'K' for _, source in judged)


def test_an_exact_draft_is_applied_through_the_probe_and_the_pass_stops(monkeypatch):
    net, store, held, judged, kept = arrange(monkeypatch, {('-mfp64', 'F'): 0})
    assert profile_drafts.run_one(net, None, PROJ, FN, used((SN, 40))) == 'matched'
    assert judged == [('-mfp64', 'D'), ('-mfp64', 'F')] and held == ['hold', 'let go'] and not kept
    assert [outcome for outcome, _ in store.trials.values()] == ['matched']


def test_a_near_miss_is_kept_as_the_closest_attempt_and_the_pass_is_not_repeated(monkeypatch):
    net, store, held, judged, kept = arrange(monkeypatch, {('-mfp64', 'S'): 40, ('-mfp64', 'D'): 90})
    assert profile_drafts.run_one(net, None, PROJ, FN, used((SN, 40))) == 'tried'
    assert len(judged) == 3 and kept == [(40, 'S')]
    (outcome, feedback), = store.trials.values()
    assert outcome == 'tried' and feedback['best']['score'] == 40 and feedback['best']['text'] == 'saved C'
    assert profile_drafts.run_one(net, None, PROJ, FN, used((SN, 40))) == 'done' and len(judged) == 3


def test_a_new_profile_or_a_new_draft_makes_the_function_worth_another_pass(monkeypatch):
    net, store, held, judged, kept = arrange(monkeypatch, {})
    assert profile_drafts.run_one(net, None, PROJ, FN, used((SN, 40))) == 'tried'
    other = {'toolchain': 'sn-n64-281', 'flags': ['-O1']}
    assert profile_drafts.run_one(net, None, PROJ, FN, used((SN, 40), (other, 1))) == 'tried'
    assert profile_drafts.run_one(net, None, PROJ, {**FN, 'seed': 'new'}, used((SN, 40), (other, 1))) == 'tried'
    assert len(store.trials) == 3


def test_a_closer_attempt_kept_under_another_profile_is_repaired_there_until_a_child_is_exact(monkeypatch):
    """A function at 465 under KMC had a 50 kept under SN 2.8.1 (an agent's try_compiler) that one library child made
    exact, and nothing repaired it: the pairs here scored worse than its best and the repairs ran at a level only."""
    prior = {**SN, 'score': 50, 'source': 'K'}
    net, store, held, judged, kept = arrange(monkeypatch, {('-mfp64', 'K1'): 0}, children={'K': ['K0', 'K1']},
                                             prior=prior)
    assert profile_drafts.run_one(net, None, PROJ, FN, used((SN, 40))) == 'matched'
    assert judged[-2:] == [('-mfp64', 'K0'), ('-mfp64', 'K1')]
    (outcome, feedback), = store.trials.values()
    assert outcome == 'matched' and feedback['best']['text'] == 'repaired kept attempt'


def test_a_closer_pair_is_repaired_and_its_better_child_kept(monkeypatch):
    net, store, held, judged, kept = arrange(monkeypatch, {('-mfp64', 'S'): 40, ('-mfp64', 'S1'): 20},
                                             children={'S': ['S1'], 'S1': []})
    assert profile_drafts.run_one(net, None, PROJ, FN, used((SN, 40))) == 'tried'
    assert kept == [(20, 'S1')]


def test_a_close_attempt_is_repaired_past_the_first_batch_and_through_several_rounds(monkeypatch):
    """A 45-instruction string drawer kept at 125 under SN 2.7.2: the child that led to the match was the 41st, and the
    pass stopped at 32 compiles, so the function counted as finished and nothing tried it again."""
    first = [f'A{n}' for n in range(50)]
    second = [f'B{n}' for n in range(60)]
    children = {'K': first, 'A40': second, 'B55': ['C0'], 'C0': ['D0']}
    prior = {**SN, 'score': 125, 'source': 'K'}
    scores = {('-mfp64', 'A40'): 65, ('-mfp64', 'B55'): 60, ('-mfp64', 'C0'): 45, ('-mfp64', 'D0'): 0}
    net, store, held, judged, kept = arrange(monkeypatch, scores, children=children, prior=prior)
    assert profile_drafts.run_one(net, None, PROJ, FN, used((SN, 40))) == 'matched'
    assert judged[-1] == ('-mfp64', 'D0')
    assert len([text for _, text in judged if text[0] in 'ABCD']) <= neighbour_levels.CLOSE_BUDGET


def test_a_close_attempts_allowance_is_bounded_and_a_farther_ones_is_the_small_one(monkeypatch):
    many = [f'A{n}' for n in range(1000)]
    for score, budget in ((125, neighbour_levels.CLOSE_BUDGET), (250, neighbour_levels.REPAIR_BUDGET)):
        net, store, held, judged, kept = arrange(monkeypatch, {}, children={'K': many},
                                                 prior={**SN, 'score': score, 'source': 'K'})
        assert profile_drafts.run_one(net, None, PROJ, FN, used((SN, 40))) == 'tried'
        assert len([text for _, text in judged if text.startswith('A')]) == budget


def test_nothing_is_repaired_under_another_profile_when_no_attempt_there_beats_the_best(monkeypatch):
    net, store, held, judged, kept = arrange(monkeypatch, {}, children={'D': ['X'], 'S': ['X']},
                                             prior={**SN, 'score': 900, 'source': 'K'})
    assert profile_drafts.run_one(net, None, PROJ, FN, used((SN, 40))) == 'tried'
    assert ('-mfp64', 'X') not in judged and ('-mfp64', 'K') not in judged


def test_a_newly_kept_attempt_makes_the_function_worth_another_pass():
    assert profile_drafts.marker(FN, [SN]) != profile_drafts.marker(FN, [SN], {**SN, 'score': 50, 'source': 'K'})
    assert (profile_drafts.marker(FN, [SN], {**SN, 'score': 50, 'source': 'K'})
            != profile_drafts.marker(FN, [SN], {**SN, 'score': 50, 'source': 'K2'}))


def test_an_exact_pair_waiting_for_approval_is_recorded_and_not_judged_again(monkeypatch):
    waiting = deep_permuter.SearchLimit('Exact match found with sn-n64-281 ...; it waits for your approval')
    net, store, held, judged, kept = arrange(monkeypatch, {('-mfp64', 'D'): waiting})
    assert profile_drafts.run_one(net, None, PROJ, FN, used((SN, 40))) == 'waiting'
    assert [outcome for outcome, _ in store.trials.values()] == ['waiting'] and held[-1] == 'let go'


def test_a_stop_leaves_the_function_unfinished(monkeypatch):
    net, store, held, judged, kept = arrange(monkeypatch, {})
    stop = threading.Event()
    stop.set()
    assert profile_drafts.run_one(net, None, PROJ, FN, used((SN, 40)), stop.is_set) == 'stopped'
    assert not store.trials and not judged and held == ['hold', 'let go']


def test_a_function_another_worker_holds_is_left_for_later(monkeypatch):
    net, store, held, judged, kept = arrange(monkeypatch, {}, hold=False)
    assert profile_drafts.run_one(net, None, PROJ, FN, used((SN, 40))) == 'busy'
    assert not judged and not store.trials


def test_a_project_mode_build_or_a_room_is_left_alone(monkeypatch):
    net, store, held, judged, kept = arrange(monkeypatch, {})
    monkeypatch.setattr(profile_drafts, 'supported', lambda n, p: False)
    assert profile_drafts.run_one(net, None, PROJ, FN, used((SN, 40))) == 'skip' and not held


def test_the_texts_are_the_stored_draft_a_fresh_draft_and_the_saved_c_each_once(monkeypatch):
    from decompnet.app import match_brief
    monkeypatch.setattr(match_brief, 'draft', lambda net, proj, fn: fn['seed'])
    assert profile_drafts.texts(None, PROJ, FN) == [('stored draft', FN['seed']), ('saved C', FN['best_source'])]
    monkeypatch.setattr(match_brief, 'draft', lambda net, proj, fn: 'int f(void) { return 3; }')
    assert [which for which, _ in profile_drafts.texts(None, PROJ, FN)] == ['stored draft', 'fresh draft', 'saved C']


# --- the drafter runs it ----------------------------------------------------------------------------------------------

def test_the_drafter_runs_every_open_function_once_on_its_own_stoppable_worker_group(monkeypatch):
    from decompnet.app import project_activity, purpose_work
    seen, groups, look = [], [], [('a',)]
    monkeypatch.setattr(project_activity, 'active', lambda net, slug: True)
    monkeypatch.setattr(profile_drafts, 'supported', lambda net, proj: True)
    monkeypatch.setattr(profile_drafts, 'look', lambda net, proj: tuple(look))
    monkeypatch.setattr(profile_drafts, 'used_profiles', lambda net, proj: [])
    monkeypatch.setattr(profile_drafts, 'open_functions', lambda net, proj: list(range(1, 60)))
    busy = {5}

    def run_one(net, agent, proj, fn, used, cancelled):
        groups.extend(row['title'] for row in purpose_work.snapshot())
        seen.append(fn['id'])
        return 'busy' if fn['id'] in busy else 'matched' if fn['id'] == 9 else 'tried'
    monkeypatch.setattr(profile_drafts, 'run_one', run_one)
    store = SimpleNamespace(one=lambda sql, fid: {'id': fid})
    net = SimpleNamespace(project_row=lambda slug: {'id': 1, 'slug': slug}, project_store=lambda pid: store,
                          local_agent=lambda name: (SimpleNamespace(name=name, id=1), ''))
    drafter, st = drafts.Drafter(net), drafts.State()
    last = drafter._other_profiles('p', st, 'mark', None)
    assert sorted(seen) == list(range(1, 60)), 'every open function in one pass, no batch the user clicks through'
    assert 'Drafts under other profiles' in groups and st.profiles_matched == 1 and st.current == ''
    seen.clear()
    busy.clear()
    assert drafter._other_profiles('p', st, 'mark', last) == last and seen == [5], 'only the held one again'
    seen.clear()
    assert drafter._other_profiles('p', st, 'mark', last) == last and seen == [], 'nothing changed: no pass'
    look.append(('b',))  # (a profile got its first match)
    last = drafter._other_profiles('p', st, 'mark', last)
    assert len(seen) == 59
    seen.clear()
    st.profiles_stop.set()
    look.append(('c',))
    assert drafter._other_profiles('p', st, 'mark', last) == last and seen == [], 'its Stop holds'
    drafter.jobs['p'] = st
    assert 'profiles_stop' not in drafter.status('p') and json.dumps(drafter.status('p'))


def test_an_idle_project_is_left_for_when_it_is_worked_on_again(monkeypatch):
    from decompnet.app import project_activity
    monkeypatch.setattr(project_activity, 'active', lambda net, slug: False)
    monkeypatch.setattr(profile_drafts, 'supported', lambda net, proj: True)
    monkeypatch.setattr(profile_drafts, 'look', lambda net, proj: ())
    monkeypatch.setattr(profile_drafts, 'used_profiles', lambda net, proj: [])
    monkeypatch.setattr(profile_drafts, 'open_functions', lambda net, proj: [1, 2])
    monkeypatch.setattr(profile_drafts, 'run_one', lambda *a: pytest.fail('an idle project was judged'))
    net = SimpleNamespace(project_row=lambda slug: {'id': 1, 'slug': slug},
                          local_agent=lambda name: (SimpleNamespace(name=name, id=1), ''))
    assert drafts.Drafter(net)._other_profiles('p', drafts.State(), 'mark', None) is None


# --- on the N64 demo game, with the real compiler ---------------------------------------------------------------------

@pytest.fixture(scope='module')
def demo(tmp_path_factory):
    import shutil
    import subprocess
    import sys

    from decompnet import consoles, toolchains
    from decompnet.app.engine import RomNetwork
    from tests.test_consoles import ROOT
    n64 = consoles.get('n64')
    for tool in n64.demo_tools:
        try:
            ok = toolchains.get(tool).supported and toolchains.installed(tool) is not None
        except toolchains.ToolchainError:
            ok = shutil.which(tool) is not None
        if not ok:
            pytest.skip(f'the N64 demo needs {tool}')
    folder = ROOT / 'projects' / n64.demo
    key = folder / 'build' / 'demo.json'
    if not key.exists():
        subprocess.run([sys.executable, str(folder / 'build.py')], check=True)
    built = json.loads(key.read_text())
    work = tmp_path_factory.mktemp('profile-drafts')
    net = RomNetwork(work / 'app.db', work)
    slug = net.import_rom(folder / 'build' / built['game'], confirmed=True, log=lambda *_: None)
    return net, slug, built['symbols']


def test_an_exact_draft_under_a_profile_other_matches_use_is_applied_to_that_function_only(demo, monkeypatch):
    """A function sits under a wrong per-function setting (-O0 here); another function matched under the project's
    profile. The pass judges the drafts and the saved C under that profile, and `suggest` applies the exact one for
    this function alone: the project's default and its ranges stay as they were."""
    from decompnet.app import project_activity
    from tests.test_consoles import _function
    net, slug, symbols = demo
    monkeypatch.setattr(project_activity, 'active', lambda n, s: True)
    proj = net.project_row(slug)
    default = net.cfg(proj)['compiler']
    agent, _ = net.local_agent('drafts-agent')
    donor, donor_source = _function(net, slug, symbols, 'abs_s32')
    net.claim(agent, slug, donor)
    assert net.attempt(agent, donor, donor_source, slug)['matched']
    name, source = _function(net, slug, symbols, 'checksum_save')
    fn = net._function(name, slug)
    wrong = {'toolchain': default['toolchain'], 'flags': [f if f != '-O2' else '-O0' for f in default['flags']]}
    net._update_cfg(slug, lambda cfg: cfg.setdefault('compiler_ranges', []).append(
        {'start': fn['vram'], 'end': fn['vram'] + fn['size'], **wrong}))
    net.claim(agent, slug, name)
    assert not net.attempt(agent, name, source, slug)['matched'], 'the wrong profile must not match'
    net.release(agent, name, '', slug)
    proj, fn = net.project_row(slug), net._function(name, slug)
    used = profile_drafts.used_profiles(net, proj)
    assert (default['toolchain'], tuple(default['flags'])) in {profile_drafts.key(p) for p in used}
    runner, _ = net.local_agent('autopilot')
    started = time.monotonic()
    assert profile_drafts.run_one(net, runner, proj, fn, used) == 'matched'
    assert time.monotonic() - started < 120
    fresh = net._function(name, slug)
    assert fresh['status'] == 'matched' and fresh['best_score'] == 0
    cfg = net.cfg(net.project_row(slug))
    assert cfg['compiler'] == default and len(cfg.get('compiler_ranges', [])) == 1


def test_a_stop_of_drafts_under_other_profiles_lasts_until_the_project_is_opened_again():
    """Stopping only that Background work row held until the app restarted, even across reopening the project."""
    from decompnet.app.project_activity import Activity
    clock = [0.0]
    activity = Activity(SimpleNamespace(sessions={}), SimpleNamespace(jobs={}), clock=lambda: clock[0], lease=30)
    net = SimpleNamespace(project_activity=activity)
    drafter, st = drafts.Drafter(net), drafts.State()
    activity.touch('p')
    drafter._stop_profiles('p', st)
    for _ in range(5):  # the user still looks at the project they stopped it in: the Stop holds
        clock[0] += 10
        activity.touch('p')
        drafter._resume_profiles('p', st)
        assert st.profiles_stop.is_set()
    clock[0] += 120  # away, then the project is opened again
    activity.touch('p')
    drafter._resume_profiles('p', st)
    assert not st.profiles_stop.is_set() and st.profiles_stopped_visit is None
    other = drafts.State()
    other.profiles_stop.set()  # (set some other way, with no visit recorded: left alone)
    clock[0] += 120
    activity.touch('p')
    drafter._resume_profiles('p', other)
    assert other.profiles_stop.is_set()


# `lw $t0,0($a0); addu $t1,$t0,$t0`: a loaded value used at once, so the target is -mips2
MIPS2_TARGET = bytes.fromhex('8c880000 01084821 03e00008 00000000'.replace(' ', ''))
IDO = {'toolchain': 'ido-5.3', 'flags': ['-O1', '-mips1']}


def test_a_pair_under_an_instruction_set_the_target_refutes_is_planned_under_the_one_it_shows():
    three = {'toolchain': 'ido-5.3', 'flags': ['-O2', '-mips3', '-32']}
    plan = profile_drafts.plan('mips', IDO, used((three, 9)), MIPS2_TARGET)
    assert keys(plan) == [('ido-5.3', '-O2 -mips2 -32')]
    ranged = {**IDO, 'flags': ['-O1', '-mips3']}  # a function that is -mips3 itself keeps it
    assert keys(profile_drafts.plan('mips', ranged, used((three, 9)), bytes(16))) == [('ido-5.3', '-O2 -mips3 -32')]


def test_a_refuted_kept_attempt_is_not_repaired_there_and_the_draft_is_repaired_under_the_shown_set(monkeypatch):
    lead = {'score': 50, 'source': 'K', 'toolchain': 'ido-5.3', 'flags': ['-O2', '-mips3']}
    net, store, held, judged, kept = arrange(monkeypatch, {('-mips2', 'D'): 900, ('-mips2', 'F'): 950, ('-mips2', 'E'): 0},
                                             prior=lead, children={'D': ['E']})
    monkeypatch.setattr('decompnet.project.compiler_for', lambda cfg, vram, fn=None: IDO)
    fn = {**FN, 'target': MIPS2_TARGET}
    assert profile_drafts.run_one(net, None, PROJ, fn, used(({**IDO, 'flags': ['-O2', '-mips2']}, 40))) == 'matched'
    assert ('-mips3', 'K') not in judged and ('-mips2', 'E') in judged


# --- the function's own flags with -g ---------------------------------------------------------------------------------

DEBUG = ('gcc-2.7.2-kmc', '-G0 -mips3 -O2 -g')
MARKED = {**FN, 'best_score': 2000, 'n_insns': 99, 'asm': 'lui $at, 0x3F80\nmtc1 $at, $f0\nnop\njr $ra\nnop\n'}


def with_g(monkeypatch, scores, **kw):
    net, store, held, judged, kept = arrange(monkeypatch, scores, **kw)
    net.debug_flag_variants = CompilerMixin.debug_flag_variants
    return net, store, held, judged, kept


def test_a_far_draft_is_judged_with_g_though_no_matched_function_uses_it(monkeypatch):
    """No score gate: drafts near 2000 needed only -g, and every trial of it waited for a near miss."""
    assert keys(profile_drafts.plan('mips', KMC, [], b'', debug=[*KMC['flags'], '-g'])) == [DEBUG]
    net, store, held, judged, kept = with_g(monkeypatch, {('-g', 'F'): 0})
    assert profile_drafts.run_one(net, None, PROJ, {**FN, 'best_score': 2000}, []) == 'matched'
    assert judged == [('-g', 'D'), ('-g', 'F')]


def test_where_the_target_shows_g_the_draft_is_repaired_with_it_even_when_another_text_is_closer(monkeypatch):
    scores = {('-g', 'D'): 730, ('-g', 'F'): 900, ('-g', 'S'): 400, ('-g', 'D1'): 0}
    net, store, held, judged, kept = with_g(monkeypatch, scores, children={'D': ['D1'], 'S': []})
    assert profile_drafts.run_one(net, None, PROJ, MARKED, []) == 'matched'
    assert judged[-1] == ('-g', 'D1')
    # without the marks only the closest text is repaired
    net, store, held, judged, kept = with_g(monkeypatch, scores, children={'D': ['D1'], 'S': []})
    assert profile_drafts.run_one(net, None, PROJ, {**MARKED, 'asm': ''}, []) == 'tried'
    assert ('-g', 'D1') not in judged
