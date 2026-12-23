"""The profile probe (app/profile_probe.py): which per-function compiler profiles an open function's target points to,
and the bounded, durable judging of them. Rules first (no compiler), then the runner, then the N64 demo game."""
import json
import struct
from collections import Counter
from types import SimpleNamespace

import pytest

from decompnet import consoles
from decompnet.app import deep_permuter, opt_levels, profile_probe
from decompnet.arch import mips_profile_evidence as evidence
from decompnet.consoles.n64 import profile_probes as n64_probes

SN = {'toolchain': 'sn-n64-281', 'flags': '-G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64'.split()}
JR, NOP = 0x03E00008, 0
ADDIU_SP = 0x27BD0018
LUI_AT = 0x3C010000 | 0x8001
LWC1_AT = (0x31 << 26) | (1 << 21) | (2 << 16)  # lwc1 $f2, 0($at)
LDC1 = (0x35 << 26) | (4 << 21) | (2 << 16)
N64 = consoles.get('n64')


def facts(own=SN, **kwargs):
    return profile_probe.Facts(own=own, **kwargs)


def keys(plan):
    return [(p['toolchain'], ' '.join(p['flags']), p['family']) for p in plan]


# --- the target's bytes -------------------------------------------------------------------------------------------

def test_an_epilogue_with_a_fillable_slot_is_what_sn_2_8_1_never_leaves():
    assert evidence.ends_jr_ra_nop([0x8FBF0014, ADDIU_SP, JR, NOP]) is True
    assert evidence.ends_jr_ra_nop([0x8FBF0014, ADDIU_SP, JR, ADDIU_SP]) is False  # slot filled
    assert evidence.ends_jr_ra_nop([JR, NOP]) is False  # nothing a scheduler could move
    assert evidence.ends_jr_ra_nop([1, 2, 0x0C000000, JR, NOP]) is False  # the call's own slot is not a candidate


def test_a_float_pool_read_through_at_and_an_ldc1_are_found_in_the_words():
    assert evidence.float_pool_through_at([LUI_AT, LWC1_AT]) is True
    assert evidence.float_pool_through_at([0x3C020000 | 0x8001, LWC1_AT]) is False  # not $at
    assert evidence.uses_ldc1([1, LDC1]) and not evidence.uses_ldc1([1, 2])
    assert evidence.words_of(struct.pack('>2I', 1, 2)) == [1, 2] and evidence.words_of(b'') == []


# --- the decision -----------------------------------------------------------------------------------------------------

def test_nothing_in_the_target_means_no_probe_and_no_compile():
    assert profile_probe.plan(N64, facts(words=[0x8FBF0014, ADDIU_SP, JR, ADDIU_SP])) == []


def test_fp_rows_only_point_to_the_other_register_file():
    rows = [('>', 'lwc1 $f2, 0x0($a0)', 'lwc1 $f1, 0x0($a0)'), (' ', 'jr $ra', 'jr $ra')]
    plan = profile_probe.plan(N64, facts(words=[1, 2, 3, 4], rows=rows))
    assert keys(plan)[0][2:] == ('fp',) and '-mfp32' in plan[0]['flags'] and '-mfp64' not in plan[0]['flags']


def test_a_float_pool_through_at_with_fp_evidence_adds_the_pair_with_g8():
    rows = [('>', 'lwc1 $f2, 0x0($a0)', 'lwc1 $f1, 0x0($a0)')]
    plan = profile_probe.plan(N64, facts(words=[LUI_AT, LWC1_AT, 1, 2], rows=rows))
    pair = next(p for p in plan if p['family'] == 'small_data_fp')
    assert '-G8' in pair['flags'] and '-mfp32' in pair['flags'] and '-G0' not in pair['flags']
    assert [p['family'] for p in plan].index('fp') < [p['family'] for p in plan].index('small_data_fp')


def test_the_pair_needs_the_float_pool_evidence():
    rows = [('>', 'lwc1 $f2, 0x0($a0)', 'lwc1 $f1, 0x0($a0)')]
    assert all(p['family'] != 'small_data_fp' for p in profile_probe.plan(N64, facts(words=[1, 2, 3, 4], rows=rows)))


def test_a_fillable_nop_epilogue_points_to_sn_2_7_2_builds_in_both_flag_sets():
    plan = profile_probe.plan(N64, facts(words=[0x8FBF0014, ADDIU_SP, JR, NOP]))
    assert keys(plan) == [(t, ' '.join(f), 'sn272') for t in ('sn-n64-272-0001', 'sn-n64-272-0004', 'sn-n64-272-0006')
                          for f in n64_probes.SN_272_FLAGS]


PACK = 'sn-n64-272-0001-as0004'
PACK_FLAGS = [' '.join(f) for f in n64_probes.AS0004_FLAGS]


def pack_keys(plan):
    return [(p['toolchain'], ' '.join(p['flags'])) for p in plan if p['toolchain'] == PACK]


def test_an_ldc1_target_tries_the_0004_assembler_pack_first():
    plan = profile_probe.plan(N64, facts(words=[LDC1, ADDIU_SP, JR, NOP]))
    assert [(p['toolchain'], ' '.join(p['flags'])) for p in plan][:3] == [(PACK, f) for f in PACK_FLAGS]
    assert PACK_FLAGS[0] == '-G0 -mips3 -O2 -mgas -meb -mhard-float'


def test_the_pack_leads_the_flag_variants_of_the_functions_own_compiler():
    rows = [('>', 'lwc1 $f2, 0x0($a0)', 'lwc1 $f1, 0x0($a0)')]  # FP register rows: `-mfp32` would be planned
    plan = profile_probe.plan(N64, facts(words=[LDC1, ADDIU_SP, JR, ADDIU_SP], rows=rows))
    assert [p['toolchain'] for p in plan][:3] == [PACK] * 3
    assert 'fp' in {p['family'] for p in plan[3:]}  # the flag variants still follow


def test_the_pack_is_offered_for_an_ldc1_target_whatever_the_profile_or_epilogue():
    filled = [LDC1, 0x8FBF0014, ADDIU_SP, JR, ADDIU_SP]  # the delay slot is filled: no `jr ra; nop` tell
    on_281 = profile_probe.plan(N64, facts(words=filled))
    assert [k for _, k in pack_keys(on_281)] == PACK_FLAGS
    for own in ({'toolchain': 'sn-n64-272-0004', 'flags': ['-G0', '-mips3', '-O2']},
                {'toolchain': 'sn-n64-272-0001', 'flags': ['-G8', '-mips2', '-O2']},
                {'toolchain': 'gcc-2.7.2-kmc', 'flags': ['-O2']}):
        plan = profile_probe.plan(N64, facts(own=own, words=filled))
        assert [k for _, k in pack_keys(plan)] == PACK_FLAGS, own
    # the nop epilogue on 2.8.1 still adds its own 2.7.2 probes, and the pack is not planned twice
    both = profile_probe.plan(N64, facts(words=[LDC1, ADDIU_SP, JR, NOP]))
    assert len(pack_keys(both)) == len(set(pack_keys(both))) == 3
    assert any(p['family'] == 'sn272' for p in both)


def test_the_pack_on_its_own_profile_is_not_judged_under_those_same_settings_again():
    own = {'toolchain': PACK, 'flags': PACK_FLAGS[1].split()}
    plan = profile_probe.plan(N64, facts(own=own, words=[LDC1, JR, NOP]))
    assert [k for _, k in pack_keys(plan)] == [PACK_FLAGS[0], PACK_FLAGS[2]]


def test_no_ldc1_means_the_pack_is_not_offered():
    assert pack_keys(profile_probe.plan(N64, facts(words=[0x8FBF0014, ADDIU_SP, JR, NOP]))) == []
    assert pack_keys(profile_probe.plan(N64, facts(words=[0x8FBF0014, ADDIU_SP, JR, ADDIU_SP]))) == []


def test_a_pack_that_is_not_installed_is_not_offered():
    plan = profile_probe.plan(N64, facts(words=[LDC1, ADDIU_SP, JR, NOP], ready=lambda t: t != PACK))
    assert pack_keys(plan) == [] and plan  # the 2.7.2 builds that are installed are still planned


def test_only_installed_toolchains_are_planned():
    plan = profile_probe.plan(N64, facts(words=[0x8FBF0014, ADDIU_SP, JR, NOP], ready=lambda t: t == 'sn-n64-272-0004'))
    assert {p['toolchain'] for p in plan} == {'sn-n64-272-0004'}


@pytest.mark.parametrize('extra', [[], ['-g']])
def test_a_kmc_function_that_releases_its_frame_before_a_nop_slot_leads_with_sn_2_7_2(extra):
    # KMC GCC 2.7.2 at -O2 puts the release in the slot; `-g` only imitates the empty one
    flags = '-G0 -mips3 -mgp32 -mfp32 -O2'
    own = {'toolchain': 'gcc-2.7.2-kmc', 'flags': [*flags.split(), *extra]}
    plan = profile_probe.plan(N64, facts(own=own, words=[0x8FBF0014, ADDIU_SP, JR, NOP]))
    assert keys(plan) == [(t, flags, 'sn272') for t in ('sn-n64-272-0006', 'sn-n64-272-0004', 'sn-n64-272-0001')]
    assert all(p['lead'] for p in plan)


def test_a_kmc_epilogue_that_says_nothing_has_no_sn_2_7_2_probe():
    own = {'toolchain': 'gcc-2.7.2-kmc', 'flags': ['-O2']}
    assert profile_probe.plan(N64, facts(own=own, words=[0x8FBF0014, JR, ADDIU_SP])) == []  # KMC's own epilogue
    assert profile_probe.plan(N64, facts(own=own, words=[1, 2, 0x24020001, JR, NOP])) == []  # KMC leaves this one too
    unfilled = {'toolchain': 'gcc-2.7.2-kmc', 'flags': ['-O0']}  # no level fills it
    assert profile_probe.plan(N64, facts(own=unfilled, words=[0x8FBF0014, ADDIU_SP, JR, NOP])) == []


def test_library_code_points_to_kmc_with_its_own_flags():
    plan = profile_probe.plan(N64, facts(words=[1, 2, 3, 4], sdk=True))
    assert keys(plan) == [('gcc-2.7.2-kmc', '-G0 -mips3 -O2 -mgp32 -mfp32', 'kmc_library')]


def test_a_function_already_built_with_kmc_has_no_kmc_probe():
    own = {'toolchain': 'gcc-2.7.2-kmc', 'flags': ['-O2']}
    assert profile_probe.plan(N64, facts(own=own, sdk=True)) == []


@pytest.mark.parametrize('name,found', [('osSetIntMask', True), ('__osViInit', True), ('__rmonSendReply', True),
                                        ('__scHandleRetrace', True), ('osprint', False), ('func_80001234', False)])
def test_libultra_names(name, found):
    assert bool(profile_probe.LIBRARY_NAME.match(name)) is found


def test_the_profile_most_matched_neighbours_use_comes_first():
    other = ('sn-n64-272-0001', ('-G0', '-mips3', '-O2', '-mgas', '-meb', '-mhard-float'))
    mine = (SN['toolchain'], tuple(SN['flags']))
    plan = profile_probe.plan(N64, facts(words=[0x8FBF0014, ADDIU_SP, JR, NOP], votes=Counter({other: 8, mine: 2}), read=10))
    assert keys(plan)[0] == ('sn-n64-272-0001', '-G0 -mips3 -O2 -mgas -meb -mhard-float', 'neighbours')
    assert len(plan) == len(set(keys(plan))) and keys(plan).count(keys(plan)[0]) == 1  # no profile twice


def test_a_weak_neighbour_vote_is_not_evidence():
    other = ('sn-n64-272-0001', ('-O2',))
    assert profile_probe.plan(N64, facts(votes=Counter({other: 2}), read=2)) == []
    assert profile_probe.plan(N64, facts(votes=Counter({other: 3}), read=9)) == []


def test_the_plan_is_bounded():
    assert len(profile_probe.plan(N64, facts(words=[LDC1, ADDIU_SP, JR, NOP], sdk=True))) <= profile_probe.MAX_PROBES


def test_a_target_that_keeps_a_frame_pointer_is_named_unoptimised_in_the_brief():
    words = [ADDIU_SP, 0xAFBE0010, 0x03A0F021, JR, NOP]  # ... sw $fp; addu $fp, $sp, $zero
    code = struct.pack('>5I', *words)
    own = {'toolchain': 'gcc-2.7.2-kmc', 'flags': ['-G0', '-mips3', '-O1']}
    assert '-G0 -mips3 -O0' in profile_probe.unoptimised_hint('mips', own, code)
    assert profile_probe.unoptimised_hint('mips', {**own, 'flags': ['-O0']}, code) == ''
    assert profile_probe.unoptimised_hint('mips', {**own, 'toolchain': 'ido-7.1'}, code) == ''
    assert profile_probe.unoptimised_hint('mips', own, struct.pack('>3I', ADDIU_SP, JR, NOP)) == ''


def test_a_prologue_that_saves_everything_before_copying_parameters_names_o1_in_the_brief():
    store = lambda reg, offset: 0xAFA00000 | reg << 16 | offset  # sw reg, offset($sp)
    move = lambda to, source: source << 21 | to << 11 | 0x21  # addu to, source, $zero
    unscheduled = [ADDIU_SP, store(31, 24), store(17, 20), store(16, 16), move(16, 4), move(17, 5), JR, NOP]
    scheduled = [ADDIU_SP, store(31, 24), store(17, 20), move(17, 5), store(16, 16), move(16, 4), JR, NOP]
    own = {'toolchain': 'gcc-2.7.2-kmc', 'flags': ['-G0', '-mips3', '-O2']}
    hint = lambda profile, words: profile_probe.unscheduled_hint('mips', profile, struct.pack(f'>{len(words)}I', *words))
    assert '-G0 -mips3 -O1' in hint(own, unscheduled)
    assert hint(own, scheduled) == ''
    assert hint({**own, 'flags': ['-O1']}, unscheduled) == ''
    assert hint({**own, 'flags': ['-O2', '-fno-schedule-insns2']}, unscheduled) == ''
    assert hint({**own, 'toolchain': 'ido-7.1'}, unscheduled) == ''
    assert hint(own, [ADDIU_SP, store(31, 24), store(16, 16), move(16, 4), JR, NOP]) == ''  # too few to say


def test_another_console_without_hints_still_gets_the_flag_rules_and_no_more():
    ps2 = consoles.get('ps2')
    own = {'toolchain': 'ee-gcc-2.95.3', 'flags': ['-O2', '-G0']}
    assert profile_probe.plan(ps2, facts(own=own, words=[0x8FBF0014, ADDIU_SP, JR, NOP], sdk=True)) == []


# --- running the plan -------------------------------------------------------------------------------------------------

class Log(list):
    def __call__(self, line):
        self.append(line)


class FakeSearch:
    def __init__(self, limit=20):
        self.log, self.limit, self.tested, self.phase = Log(), limit, 0, 'x'
        self.net = SimpleNamespace(project_store=lambda pid: FakeStore(), add_note=self._note)
        self.notes, self.stored = [], []
        FakeStore.rows = self.stored

    def check(self):
        pass

    def _note(self, agent, slug, text, name, **kwargs):
        self.notes.append((text, kwargs))


class FakeStore:
    rows = []

    def tx(self):
        rows = self.rows

        class Db:
            def __enter__(self_):
                return self_

            def __exit__(self_, *a):
                return False

            def execute(self_, sql, params=()):
                rows.append(params)
        return Db()

    def one(self, *a):
        return None


FN = {'id': 1, 'name': 'f', 'status': 'open', 'best_score': 380, 'unit': 'u'}
PROJ = {'slug': 'p', 'id': 1}


def arrange(monkeypatch, scores, plan=None, limit=20):
    seen = []
    items = plan or [{'toolchain': 't', 'flags': ['-a'], 'family': 'fp', 'why': 'w'},
                     {'toolchain': 't', 'flags': ['-b'], 'family': 'sn272', 'why': 'w'}]
    search = FakeSearch(limit)
    monkeypatch.setattr(profile_probe, 'supported', lambda net, proj: True)
    monkeypatch.setattr(profile_probe, 'gather', lambda *a: facts(own={'toolchain': 'o', 'flags': ['-o']}))
    monkeypatch.setattr(profile_probe, 'plan', lambda console, f: items)
    monkeypatch.setattr(profile_probe, 'level_probes', lambda f: [])  # (the -O levels: their own tests below)
    monkeypatch.setattr(profile_probe, 'finished', lambda *a: None)
    monkeypatch.setattr(profile_probe, 'marker_key', lambda *a: 'marker')
    monkeypatch.setattr(consoles, 'of', lambda cfg: N64)
    search.net.cfg = lambda proj: {}
    from decompnet.app import deep_profiles, project_activity
    monkeypatch.setattr(project_activity, 'active', lambda net, slug: True)

    def probe(search_, agent, proj, fn, source, profile, **kw):
        seen.append((profile['flags'][0], kw))
        search_.tested += 1
        return scores[profile['flags'][0]]
    monkeypatch.setattr(deep_profiles, 'probe', probe)
    return search, seen


def test_an_exact_probe_stops_the_pass_and_is_applied_for_the_function_only(monkeypatch):
    search, seen = arrange(monkeypatch, {'-a': 0, '-b': 5})
    assert profile_probe.run(search, None, PROJ, FN, 'C') is True
    assert [name for name, _ in seen] == ['-a'] and seen[0][1]['review_variants'] is False
    assert search.phase == 'x' and not search.notes


def test_a_non_exact_best_is_a_note_and_a_durable_record_and_changes_nothing(monkeypatch):
    search, seen = arrange(monkeypatch, {'-a': 20, '-b': None})
    assert profile_probe.run(search, None, PROJ, FN, 'C') is False
    assert len(search.notes) == 1 and 'scores 20' in search.notes[0][0] and '380' in search.notes[0][0]
    assert search.notes[0][1] == {'score_before': 380, 'score_after': 20}
    record = json.loads(search.stored[-1][4])
    assert search.stored[-1][2] == 'probed' and record['complete'] and record['best']['score'] == 20


@pytest.mark.parametrize('score', [400, 350])  # no closer, or closer by less than a tenth: logged, never a note
def test_a_profile_that_is_no_closer_says_nothing(monkeypatch, score):
    search, _ = arrange(monkeypatch, {'-a': score, '-b': None})
    assert profile_probe.run(search, None, PROJ, FN, 'C') is False
    assert not search.notes and search.stored  # recorded as finished, silently


def test_a_spent_allowance_stops_the_pass_and_leaves_it_unfinished(monkeypatch):
    search, seen = arrange(monkeypatch, {'-a': 20, '-b': 10}, limit=profile_probe.RESERVE)
    assert profile_probe.run(search, None, PROJ, FN, 'C') is False
    assert [n for n, _ in seen] == ['-a'] and not search.notes
    assert not search.stored  # a pass cut short is not finished: the next one resumes with the cached profile
    assert any('allowance is spent' in line for line in search.log)


def test_a_stop_in_the_middle_is_not_recorded_as_finished(monkeypatch):
    search, _ = arrange(monkeypatch, {'-a': 20, '-b': 10})

    def stop():
        raise deep_permuter.SearchLimit('Stopped')
    search.check = stop
    with pytest.raises(deep_permuter.SearchLimit):
        profile_probe.run(search, None, PROJ, FN, 'C')
    assert not search.stored and search.phase == 'x'


def test_a_finished_pass_is_not_planned_again(monkeypatch):
    search, seen = arrange(monkeypatch, {'-a': 20, '-b': 10})
    monkeypatch.setattr(profile_probe, 'finished', lambda *a: {'complete': True})
    assert profile_probe.run(search, None, PROJ, FN, 'C') is False and not seen


def test_an_idle_project_is_left_alone(monkeypatch):
    from decompnet.app import project_activity
    search, seen = arrange(monkeypatch, {'-a': 0, '-b': 0})
    monkeypatch.setattr(project_activity, 'active', lambda net, slug: False)
    assert profile_probe.run(search, None, PROJ, FN, 'C') is False and not seen


def test_a_planning_fault_never_stops_the_search(monkeypatch):
    search, seen = arrange(monkeypatch, {})
    monkeypatch.setattr(profile_probe, 'plan', lambda *a: 1 / 0)
    assert profile_probe.run(search, None, PROJ, FN, 'C') is False and not seen


def test_the_widened_externs_are_tried_under_a_small_data_profile(monkeypatch):
    from decompnet.app import small_data_fingerprints
    plan = [{'toolchain': 't', 'flags': ['-G8'], 'family': 'small_data', 'why': 'w'}]
    search, seen = arrange(monkeypatch, {'-G8': 50}, plan)
    monkeypatch.setattr(small_data_fingerprints, 'widened', lambda *a: ['C with arrays'])
    assert profile_probe.run(search, None, PROJ, FN, 'C') is False
    assert len(seen) == 2  # the saved C, then its widened form under the same profile


# --- the app is wired to it -------------------------------------------------------------------------------------------

def test_the_deep_permuter_and_the_autopilots_saved_source_pass_call_it():
    import inspect

    from decompnet.app.engine import autopilot
    assert 'profile_probe.run(search, agent, proj' in inspect.getsource(deep_permuter._run)
    assert 'profile_probe_autopilot' in inspect.getsource(autopilot.AutopilotMixin._autopilot_one_work)


def test_consoles_without_hints_have_the_connector_default():
    assert consoles.get('ps1').profile_probes(facts()) == [] and consoles.get('n64').profile_probes(facts()) == []


# --- on the N64 demo game, with the real compiler ---------------------------------------------------------------------

@pytest.fixture(scope='module')
def demo(tmp_path_factory):
    import subprocess
    import sys

    from decompnet import toolchains
    from decompnet.app.engine import RomNetwork
    from tests.test_consoles import ROOT
    for tool in N64.demo_tools:
        try:
            ok = toolchains.get(tool).supported and toolchains.installed(tool) is not None
        except toolchains.ToolchainError:
            import shutil
            ok = shutil.which(tool) is not None
        if not ok:
            pytest.skip(f'the N64 demo needs {tool}')
    folder = ROOT / 'projects' / N64.demo
    key = folder / 'build' / 'demo.json'
    if not key.exists():
        subprocess.run([sys.executable, str(folder / 'build.py')], check=True)
    built = json.loads(key.read_text())
    work = tmp_path_factory.mktemp('probe')
    net = RomNetwork(work / 'app.db', work)
    slug = net.import_rom(folder / 'build' / built['game'], confirmed=True, log=lambda *_: None)
    return net, slug, built['symbols']


def test_the_probe_finds_the_profile_a_function_was_built_with_and_applies_it_to_that_function_only(demo, monkeypatch):
    """The function's own setting is wrong (-O0 here); the plan names the project's real profile: judged through the
    permuter's own call, rechecked, and applied by `suggest` for this function alone."""
    from decompnet.app import project_activity
    from tests.test_consoles import _function
    net, slug, symbols = demo
    name, source = _function(net, slug, symbols, 'checksum_save')
    proj = net.project_row(slug)
    default = net.cfg(proj)['compiler']
    wrong = {'toolchain': default['toolchain'], 'flags': [f if f != '-O2' else '-O0' for f in default['flags']]}
    fn = net._function(name, slug)
    net._update_cfg(slug, lambda cfg: cfg.setdefault('compiler_ranges', []).append(
        {'start': fn['vram'], 'end': fn['vram'] + fn['size'], **wrong}))
    agent, _ = net.local_agent('probe-agent')
    net.claim(agent, slug, name)
    attempt = net.attempt(agent, name, source, slug)
    net.release(agent, name, '', slug)
    assert not attempt['matched'], 'the wrong profile must not match'
    proj, fn = net.project_row(slug), net._function(name, slug)
    neighbours = [{'toolchain': default['toolchain'], 'flags': list(default['flags']), 'family': 'test', 'why': 'the project profile'}]
    monkeypatch.setattr(profile_probe, 'plan', lambda console, f: neighbours)
    monkeypatch.setattr(profile_probe, 'level_probes', lambda f: [])
    monkeypatch.setattr(project_activity, 'active', lambda n, s: True)
    log = Log()
    log.check_cancel = lambda: None
    log.progress = lambda value: None
    search = deep_permuter.Search(net, 1, 12, log, fn)
    assert not net.cfg(proj).get('suggestions')
    probe_agent, _ = net.local_agent('probe-runner')
    assert profile_probe.run(search, probe_agent, proj, fn, fn['best_source']) is True, list(log)
    fresh = net._function(name, slug)
    assert fresh['status'] == 'matched' and fresh['best_score'] == 0
    cfg = net.cfg(net.project_row(slug))
    assert cfg['compiler'] == default  # the project's setting and every other function are unchanged
    assert len(cfg.get('compiler_ranges', [])) == 1  # (the one this test set: the probe added no range)


def test_a_probe_that_is_not_exact_applies_nothing_and_is_not_judged_twice(demo, monkeypatch):
    from decompnet.app import project_activity
    from tests.test_consoles import _function
    net, slug, symbols = demo
    name, source = _function(net, slug, symbols, 'abs_s32')
    agent, _ = net.local_agent('probe-agent-2')
    net.claim(agent, slug, name)
    net.attempt(agent, name, source.replace('-v : v', '-v : v + 1'), slug)
    net.release(agent, name, '', slug)
    proj, fn = net.project_row(slug), net._function(name, slug)
    fn = {**dict(fn), 'seed': None}  # (the demo's machine draft of this one is exact as it stands)
    default = net.cfg(proj)['compiler']
    other = {'toolchain': default['toolchain'], 'flags': [f if f != '-O2' else '-O1' for f in default['flags']],
             'family': 'test', 'why': 'a guess'}
    monkeypatch.setattr(profile_probe, 'plan', lambda console, f: [other])
    monkeypatch.setattr(profile_probe, 'level_probes', lambda f: [])
    monkeypatch.setattr(project_activity, 'active', lambda n, s: True)
    log = Log()
    log.check_cancel = lambda: None
    log.progress = lambda value: None
    search = deep_permuter.Search(net, 1, 12, log, fn)
    probe_agent, _ = net.local_agent('probe-runner-2')
    assert profile_probe.run(search, probe_agent, proj, fn, fn['best_source']) is False
    first = search.tested
    assert first >= 1 and net._function(name, slug)['status'] == 'open'
    assert profile_probe.finished(net, proj, fn, fn['best_source'], {'toolchain': default['toolchain'], 'flags': default['flags']}) is not None
    assert profile_probe.run(search, probe_agent, proj, fn, fn['best_source']) is False
    assert search.tested == first  # recorded: not compiled again


def test_the_autopilot_pass_skips_a_function_without_saved_c_and_lets_its_stop_through(monkeypatch):
    from decompnet.app import profile_probe_autopilot as lane
    net = SimpleNamespace(autopilots={'p': {'stop': SimpleNamespace(is_set=lambda: True)}})
    monkeypatch.setattr(profile_probe, 'supported', lambda n, p: True)
    assert lane.run(net, None, PROJ, {'best_source': None}) is False

    class Stopped(deep_permuter.Search):
        def __init__(self, *a, **k):
            pass
    monkeypatch.setattr(deep_permuter, 'Search', Stopped)

    def stop(*a, **kw):
        raise deep_permuter.SearchLimit('Stopped')
    monkeypatch.setattr(profile_probe, 'run', stop)
    with pytest.raises(deep_permuter.SearchLimit):
        lane.run(net, None, PROJ, {'best_source': 'C'})
    net.autopilots['p']['stop'] = SimpleNamespace(is_set=lambda: False)
    assert lane.run(net, None, PROJ, {'best_source': 'C'}) is False  # (a limit that is not a Stop just ends this function's pass)


def test_passes_recorded_before_scores_were_kept_are_redone(monkeypatch):
    # v1 records from the Deep Permuter's batch have probes without scores (the sweep's queued misses lost them):
    # a pass is looked up by the current signature only, so each is redone once
    from decompnet.app import agent_tokens
    monkeypatch.setattr(agent_tokens, 'target_scope', lambda *a: 'scope')
    key = profile_probe.marker_key(None, {'id': 1}, 'int f(void) { return 0; }', SN)
    assert key.startswith(profile_probe.SIGNATURE) and not key.startswith('profile-probe-v1:')


def test_the_machine_draft_is_judged_under_each_planned_profile_too(monkeypatch):
    # one KMC game's sweep: 26 of the 64 open functions that score at most half as much under -O1 did so through their
    # machine draft, which the probe never judged
    search, seen = arrange(monkeypatch, {'-a': 300, '-b': None})
    sources = []
    from decompnet.app import deep_profiles
    probe = deep_profiles.probe

    def judged(search_, agent, proj, fn, source, profile, **kw):
        sources.append(source)
        return 40 if source == 'DRAFT' else probe(search_, agent, proj, fn, source, profile, **kw)
    monkeypatch.setattr(deep_profiles, 'probe', judged)
    assert profile_probe.run(search, None, PROJ, {**FN, 'seed': 'DRAFT'}, 'C') is False
    assert sources == ['C', 'DRAFT', 'C', 'DRAFT']
    assert len(search.notes) == 1 and 'machine draft' in search.notes[0][0] and 'scores 40' in search.notes[0][0]
    assert 'saved C scores 380' in search.notes[0][0]
    assert json.loads(search.stored[-1][4])['best'] == {'toolchain': 't', 'flags': ['-a'], 'family': 'fp', 'score': 40,
                                                         'draft': True}


def test_a_draft_that_is_the_saved_c_is_not_judged_twice(monkeypatch):
    search, seen = arrange(monkeypatch, {'-a': 300, '-b': None})
    assert profile_probe.run(search, None, PROJ, {**FN, 'seed': 'C\n'}, 'C') is False
    assert [n for n, _ in seen] == ['-a', '-b']


FENCED = 'int g;\nvoid f(int a) {\n    do { g = a; } while (0);\n}\n'


def judged_texts(monkeypatch, score):
    """Judge by (text has a fence, compiler), and record what was judged."""
    from decompnet.app import deep_profiles
    seen = []

    def probe(search_, agent, proj, fn, source, profile, **kw):
        search_.tested += 1
        seen.append(('while (0)' in source, profile['toolchain']))
        return score[seen[-1]]
    monkeypatch.setattr(deep_profiles, 'probe', probe)
    return seen


def test_a_fence_the_other_build_does_not_need_is_opened_before_that_build_is_judged(monkeypatch):
    # an N64 function: 30 with its fence under both 2.7.2 builds, 120 without it under its own, exact under the other
    search, _ = arrange(monkeypatch, {}, plan=[{'toolchain': 'other', 'flags': ['-a'], 'family': 'project', 'why': 'w'}])
    seen = judged_texts(monkeypatch, {(True, 'other'): 30, (False, 'other'): 0})
    assert profile_probe.run(search, None, PROJ, {**FN, 'best_score': 30}, FENCED) is True
    assert seen == [(True, 'other'), (False, 'other')] and not search.notes


def test_the_plain_form_is_not_judged_under_the_functions_own_compiler_or_without_scaffolding(monkeypatch):
    plan = [{'toolchain': 'o', 'flags': ['-a'], 'family': 'fp', 'why': 'w'},
            {'toolchain': 'other', 'flags': ['-a'], 'family': 'project', 'why': 'w'}]
    search, _ = arrange(monkeypatch, {}, plan=plan)
    scores = {(True, 'o'): 380, (True, 'other'): 380, (False, 'other'): 40}
    seen = judged_texts(monkeypatch, scores)
    from decompnet.app import profile_climb
    leads = []
    monkeypatch.setattr(profile_climb, 'explore_level', lambda s, a, p, f, found: leads.extend(found))
    assert not profile_probe.run(search, None, PROJ, FN, FENCED)
    assert seen == [(True, 'o'), (True, 'other'), (False, 'other')]
    assert [(score, 'while (0)' in text) for _, text, score in leads] == [(40, False)]  # the search starts from it
    assert 'fences opened' in search.notes[0][0] and 'saved C scores 380' in search.notes[0][0]
    record = json.loads(search.stored[-1][4])
    assert record['best']['plain'] is True and all('source' not in p for p in record['probes'])
    del seen[:]
    scores[False, 'o'] = 380
    assert not profile_probe.run(search, None, PROJ, FN, FENCED.replace('do { g = a; } while (0);', 'g = a;'))
    assert seen == [(False, 'o'), (False, 'other')]


def test_the_profiles_most_of_the_project_was_proven_under_are_planned_last():
    o1 = ('gcc-2.7.2-kmc', ('-G0', '-mips3', '-O1'))
    rare = ('gcc-2.7.2-kmc', ('-G0', '-mips2', '-O2'))
    got = profile_probe.project_common(facts(common=Counter({o1: 12, rare: profile_probe.COMMON_MIN - 1})))
    assert [(p['toolchain'], tuple(p['flags']), p['family']) for p in got] == [(*o1, 'project')]
    own = {'toolchain': o1[0], 'flags': list(o1[1])}
    assert profile_probe.project_common(facts(own=own, common=Counter({o1: 12}))) == []


def test_the_brief_says_which_profile_the_neighbours_were_built_with(monkeypatch):
    from collections import Counter

    from decompnet.app import profile_detection

    own = {'toolchain': 'gcc-2.7.2-kmc', 'flags': ['-G0', '-mips3', '-O2']}
    o1 = ('gcc-2.7.2-kmc', ('-G0', '-mips3', '-O1'))
    votes = {'near': Counter({o1: 6, profile_probe.key(own): 2})}
    monkeypatch.setattr(profile_detection, 'deciding_neighbours', lambda net, proj, cfg, fn: (votes['near'], 8, 0))
    hint = profile_probe.neighbour_profile_hint(None, {}, {}, {}, own)
    assert '6 of its 8' in hint and 'more match at the project default' not in hint and '-O1' in hint and 'compiler_experiments' in hint
    assert profile_probe.neighbour_profile_hint(None, {}, {}, {}, {**own, 'flags': list(o1[1])}) == ''  # already so
    votes['near'] = Counter({o1: 4, profile_probe.key(own): 4})
    assert profile_probe.neighbour_profile_hint(None, {}, {}, {}, own) == ''  # no clear majority
    assert profile_probe.neighbour_profile_hint(None, {}, {}, {}, {**own, 'cmd': 'cc'}) == ''


def test_the_compiler_check_leaves_out_neighbours_matched_only_under_the_default(monkeypatch):
    """The brief said "8 of its 8 nearest matched neighbours use -O1" (neighbour_levels) beside a Compiler check of
    "8 of its 12": four neighbours matched under the project default with no profile of their own were still counted."""
    import sqlite3
    from types import SimpleNamespace

    kmc = {'toolchain': 'gcc-2.7.2-kmc', 'flags': ['-G0', '-mips3', '-O2']}
    o1 = {'toolchain': 'gcc-2.7.2-kmc', 'flags': ['-G0', '-mips3', '-O1']}
    rows = sqlite3.connect(':memory:')
    rows.row_factory = sqlite3.Row
    rows.execute('CREATE TABLE functions(id, project_id, name, vram, rom_offset, status, meta)')
    rows.executemany('INSERT INTO functions VALUES(?,1,?,?,?,?,NULL)', [
        (100, 'open', 0x80010000, 0x10000, 'open'),
        *((200 + n, f'p{n}', 0x80010004 + n * 4, 0x10004 + n * 4, 'matched') for n in range(8)),
        *((300 + n, f'd{n}', 0x8000FFF0 + n * 4, 0xFFF0 + n * 4, 'matched') for n in range(4))])
    store = SimpleNamespace(all=lambda sql, *args: rows.execute(sql, args).fetchall())
    net = SimpleNamespace(project_store=lambda pid: store)
    monkeypatch.setattr('decompnet.project.compiler_for',
                        lambda cfg, vram, fn=None: o1 if fn is not None and fn['name'][0] == 'p' else kmc)
    cfg = {'compiler': kmc}
    fn = {'id': 100, 'name': 'open', 'vram': 0x80010000, 'rom_offset': 0x10000}
    hint = profile_probe.neighbour_profile_hint(net, {'id': 1}, cfg, fn, kmc)
    assert '8 of its 8 nearest' in hint and '4 more match at the project default' in hint, hint


# --- every -O level ---------------------------------------------------------------------------------------------------

KMC = {'toolchain': 'gcc-2.7.2-kmc', 'flags': ['-G0', '-mips3', '-mgp32', '-mfp32', '-O2']}


def at(level, base=KMC):
    return [level if f == '-O2' else f for f in base['flags']]


def test_every_other_level_of_the_compiler_is_planned_with_the_other_flags_kept():
    got = profile_probe.level_probes(facts(own=KMC))
    assert [p['flags'] for p in got] == [at('-O0'), at('-O1'), at('-O3'), at('-Os')]
    assert {p['toolchain'] for p in got} == {'gcc-2.7.2-kmc'} and {p['family'] for p in got} == {'level'}


@pytest.mark.parametrize('toolchain, flags, expected', [
    ('mwcps2-3.0.1', ['-O4,p'], ['-O0,p', '-O1,p', '-O2,p', '-O3,p']),
    ('pspsnc-1.2.7503', ['-O2'], ['-O0', '-O1', '-O4']),
    ('agbcc', ['-mthumb-interwork', '-O2'], ['-O0', '-O1', '-O3', '-Os']),
])
def test_each_compiler_family_has_its_own_levels(toolchain, flags, expected):
    got = opt_levels.variants(toolchain, flags)
    assert [next(f for f in v if f not in ('-mips2', '-mthumb-interwork')) for v in got] == expected
    assert len(got) <= opt_levels.LEVELS_MAX


@pytest.mark.parametrize('toolchain', ['ido-7.1', 'ido-5.3'])
def test_an_ido_function_is_judged_with_g3_too(toolchain):
    """Four N64 games have about 2,200 matches at `-O2 -g3`; nothing tried -g3 in a fifth whose near-misses needed it."""
    at_o1 = opt_levels.variants(toolchain, ['-O1', '-mips1'])
    assert at_o1 == [['-g3', '-O1', '-mips1'], ['-O0', '-mips1'], ['-O2', '-mips1'], ['-O3', '-mips1'],
                     ['-g', '-mips1'], ['-g3', '-O2', '-mips1']]
    at_o3 = opt_levels.variants(toolchain, ['-O3'])
    assert at_o3[0] == ['-g3', '-O3'] and at_o3[-2:] == [['-g3', '-O2'], ['-g3', '-O1']]
    assert len(at_o3) <= opt_levels.LEVELS_MAX
    # a function that has -g3 is judged without it
    assert ['-O2', '-mips2'] in opt_levels.variants(toolchain, ['-O2', '-g3', '-mips2'])
    # no optimiser, no scheduling to change
    assert opt_levels.ido_debug_twin(['-O0', '-mips1']) is None and opt_levels.ido_debug_twin(['-g', '-mips1']) is None


def test_an_ido_function_built_g_gets_real_levels():
    """IDO ignores the -O level beside -g, so `-g -O1` was the function's own build judged again."""
    got = opt_levels.variants('ido-7.1', ['-g', '-mips1'])
    assert ['-O1', '-mips1'] in got and ['-g3', '-O2', '-mips1'] in got and not any('-g' in flags for flags in got)


IDO_PROJECT = {'toolchain': 'ido-7.1', 'flags': ['-O2', '-mips2'], 'timeout': 20}


def test_a_function_moved_off_ido_is_judged_under_the_projects_g3_too():
    """A 7-instruction setter kept a GCC profile at 10 while IDO's `-g3`, exact as it stood, was never judged."""
    got = profile_probe.plan(N64, facts(own=KMC, default=IDO_PROJECT))
    twins = [p for p in got if p['family'] == 'project_default']
    assert [(p['toolchain'], p['flags']) for p in twins] == [('ido-7.1', ['-g3', '-O2', '-mips2']),
                                                             ('ido-7.1', ['-g3', '-O1', '-mips2'])]
    # an IDO function has them among its own levels, and only an IDO project has any
    for own, default in ((IDO_PROJECT, IDO_PROJECT), ({'toolchain': 'ido-5.3', 'flags': ['-O1']}, IDO_PROJECT),
                         (SN, KMC), (KMC, None), (KMC, {'cmd': ['cc']})):
        assert profile_probe.project_default_twins(own, default) == []


def test_only_a_function_moved_off_ido_is_probed_again_for_it(monkeypatch):
    net = SimpleNamespace(cfg=lambda proj: {'compiler': IDO_PROJECT})
    monkeypatch.setattr(profile_probe, 'neighbour_lead', lambda *a: ('ido-7.1', ('-O1',)))
    assert profile_probe.marker_lead(net, PROJ, FN, IDO_PROJECT) == ('ido-7.1', ('-O1',))
    assert profile_probe.marker_lead(net, PROJ, FN, KMC) == (('ido-7.1', ('-O1',)), 'project -g3')


LW_V0, LW_T0, JR_SLOT = 0x8FA20004, 0x8D080000, 0x27BD0008  # lw $v0, 4($sp); lw $t0, 0($t0); addiu $sp, $sp, 8
USE_T0 = 0x25090001  # addiu $t1, $t0, 1
LWC1_F4, ADD_F4, CVT_D4 = 0xC4840000, 0x46062100, 0x46202120  # lwc1 $f4; add.s $f4, $f4, $f6; cvt.s.d $f4, $f4


@pytest.mark.parametrize('words, isa', [
    ([LW_T0, NOP, USE_T0], '-mips1'),
    ([LW_V0, NOP, JR, JR_SLOT], '-mips1'),  # a result just loaded, before the return
    ([LWC1_F4, NOP, ADD_F4], '-mips1'),
    ([0xC4850000, NOP, CVT_D4], '-mips1'),  # lwc1 $f5: the other half of the double
    ([LW_T0, USE_T0], '-mips2'),
    ([LWC1_F4, ADD_F4], '-mips2'),
    ([0x51000003, NOP], '-mips2'), ([LDC1], '-mips2'), ([0x4600208D], '-mips2'),  # beql, ldc1, trunc.w.s
    ([LW_T0, NOP, USE_T0, LW_T0, USE_T0], None),  # both kinds: not one build
    ([0x97A2001E, NOP, 0x8FBF0014], '-mips1'),  # lhu $v0, 0x1e($sp); nop; lw $ra: the result's load, then the epilogue
    ([0x10000003, LW_T0, USE_T0], None),  # a branch's slot: the next word does not run next
    ([0x0C000000, LW_T0, NOP], None),  # a call's slot, and a nop of something else
    ([0x44882000, NOP, ADD_F4], None),  # mtc1 waits in MIPS II code too
    ([], None),
])
def test_a_load_that_is_waited_for_tells_mips1_from_mips2(words, isa):
    assert evidence.mips_isa(words) == isa


def test_an_ido_function_whose_code_shows_no_instruction_set_is_judged_under_the_other_one_too():
    """An SDK routine of 39 instructions on a `-mips1` profile: every load was followed by a `lui`, and it was exact
    only under `-mips2`."""
    own = {'toolchain': 'ido-5.3', 'flags': ['-O1', '-mips1']}
    words = [LW_T0, LUI_AT, LW_T0, LUI_AT]
    assert evidence.mips_isa(words) is None
    got = [p['flags'] for p in profile_probe.level_probes(facts(own=own, words=words))]
    assert got[:2] == [['-g3', '-O1', '-mips1'], ['-O1', '-mips2']] and len(got) <= opt_levels.LEVELS_MAX + 1
    assert [f for f in got if '-mips2' in f] == [['-O1', '-mips2']]
    shown = [p['flags'] for p in profile_probe.level_probes(facts(own=own, words=[LW_T0, NOP, USE_T0]))]
    assert not any('-mips2' in f for f in shown)
    assert opt_levels.ido_unshown_isa('gcc-2.7.2-kmc', ['-O2', '-mips2'], words) is None


def test_an_ido_function_is_judged_under_the_instruction_set_its_loads_show():
    """Five near-misses of one game were exact as they stood under `-mips1`, which no probe tried on a `-mips2` default."""
    got = profile_probe.level_probes(facts(own=IDO_PROJECT, words=[LW_T0, NOP, USE_T0]))
    assert got[0]['flags'] == ['-O2', '-mips1'] and ['-g3', '-O1', '-mips1'] in [p['flags'] for p in got]
    assert all('-mips1' in p['flags'] and p['family'] == 'level' for p in got) and len(got) <= opt_levels.LEVELS_MAX + 1
    back = profile_probe.level_probes(facts(own={'toolchain': 'ido-7.1', 'flags': ['-O1', '-mips1']}, words=[LW_T0, USE_T0]))
    assert back[0]['flags'] == ['-O1', '-mips2']
    # nothing shown, or nothing to change: the function's own instruction set, as before
    for words, own in (([], IDO_PROJECT), ([LW_T0, USE_T0], IDO_PROJECT)):
        assert [p['flags'] for p in profile_probe.level_probes(facts(own=own, words=words))] == \
            opt_levels.variants(own['toolchain'], own['flags'])
    assert opt_levels.ido_isa('gcc-2.7.2-kmc', ['-O2', '-mips2'], [LW_T0, NOP, USE_T0]) is None
    assert opt_levels.ido_isa('ido-7.1', ['-O2', '-mips3'], [LW_T0, NOP, USE_T0]) is None
    # a function moved to another compiler: the project's flags get it too
    moved = profile_probe.project_default(facts(own=KMC, default=IDO_PROJECT, words=[LW_T0, NOP, USE_T0]))
    assert [p['flags'] for p in moved] == [['-g3', '-O2', '-mips1'], ['-g3', '-O1', '-mips1']]


def test_only_a_function_with_the_other_instruction_set_is_probed_again_and_may_be_searched(monkeypatch):
    from decompnet.app import profile_climb
    net = SimpleNamespace(cfg=lambda proj: {'compiler': IDO_PROJECT})
    monkeypatch.setattr(profile_probe, 'neighbour_lead', lambda *a: None)
    fn = lambda *words: {**FN, 'vram': 0x80000400, 'target': struct.pack(f'>{len(words)}I', *words)}
    assert profile_probe.marker_lead(net, PROJ, fn(LW_T0, NOP, USE_T0), IDO_PROJECT) == (None, 'isa')
    assert profile_probe.marker_lead(net, PROJ, fn(LW_T0, USE_T0), IDO_PROJECT) is None
    level = {'toolchain': 'ido-7.1', 'flags': ['-g3', '-O1', '-mips1']}
    search = SimpleNamespace(net=net)
    assert profile_climb.level_variant(search, PROJ, fn(LW_T0, NOP, USE_T0), level)
    assert not profile_climb.level_variant(search, PROJ, fn(LW_T0, USE_T0), level)


def test_the_brief_names_the_instruction_set_the_target_shows():
    hint = lambda own, *words: profile_probe.ido_isa_hint('mips', own, struct.pack(f'>{len(words)}I', *words))
    assert 'built -mips1' in hint(IDO_PROJECT, LW_T0, NOP, USE_T0) and '-O2 -mips1' in hint(IDO_PROJECT, LW_T0, NOP, USE_T0)
    assert hint(IDO_PROJECT, LW_T0, USE_T0) == '' == hint(KMC, LW_T0, NOP, USE_T0) == hint({'cmd': ['cc']}, LW_T0, NOP, USE_T0)


def test_ido_writes_the_load_delay_only_for_mips1(tmp_path):
    """The real compiler (skips without it): the same C, read back by the rule."""
    import subprocess

    from elftools.elf.elffile import ELFFile

    from decompnet import toolchains
    if not toolchains.installed('ido-7.1'):
        pytest.skip('IDO 7.1 is not installed')
    (tmp_path / 'b.c').write_text('int b(int **p) {\n    return **p + 1;\n}\n')
    for level in ('-O1', '-O2'):
        for isa in ('-mips1', '-mips2'):
            if subprocess.run([str(toolchains.path('ido-7.1') / 'cc'), '-c', level, isa, '-G', '0', '-non_shared', 'b.c', '-o', 'b.o'],
                              cwd=tmp_path, capture_output=True).returncode:
                pytest.skip('IDO does not run here')
            with open(tmp_path / 'b.o', 'rb') as file:
                code = ELFFile(file).get_section_by_name('.text').data()
            assert evidence.mips_isa(evidence.words_of(code)) == isa


def test_g3_is_no_level_of_another_compiler():
    assert not any('-g3' in flags for flags in opt_levels.variants('gcc-2.7.2-kmc', ['-O2']))


def test_ido_g3_keeps_the_argument_order_no_spelling_gives(tmp_path):
    """The real compiler (skips without it): the first argument's constant is loaded before the call only with -g3."""
    import subprocess

    from capstone import CS_ARCH_MIPS, CS_MODE_32, CS_MODE_BIG_ENDIAN, Cs
    from elftools.elf.elffile import ELFFile

    from decompnet import toolchains
    if not toolchains.installed('ido-7.1'):
        pytest.skip('IDO 7.1 is not installed')
    (tmp_path / 'b.c').write_text('int f(); int g();\nint b(int x, int y) {\n    int r;\n    r = f(6, 2);\n'
                                  '    g(r, g(x, y));\n    return r;\n}\n')
    base = ['-O1', '-mips1', '-G', '0', '-non_shared']
    first = {}
    for flags in (base, opt_levels.variants('ido-7.1', base)[0]):
        if subprocess.run([str(toolchains.path('ido-7.1') / 'cc'), '-c', *flags, 'b.c', '-o', 'b.o'], cwd=tmp_path,
                          capture_output=True).returncode:
            pytest.skip('IDO does not run here')
        with open(tmp_path / 'b.o', 'rb') as file:
            code = ELFFile(file).get_section_by_name('.text').data()
        text = [f'{i.mnemonic} {i.op_str}' for i in Cs(CS_ARCH_MIPS, CS_MODE_32 | CS_MODE_BIG_ENDIAN).disasm(code, 0)]
        first['-g3' in flags] = next(t for t in text if t in ('addiu $a0, $zero, 6', 'addiu $a1, $zero, 2'))
    assert first == {False: 'addiu $a1, $zero, 2', True: 'addiu $a0, $zero, 6'}


def test_flags_that_name_no_level_get_one_added_and_a_custom_command_has_none():
    assert opt_levels.variants('gcc-2.7.2-kmc', ['-G0'])[1] == ['-G0', '-O1']
    assert profile_probe.level_probes(facts(own={'toolchain': 'x', 'flags': ['-O2'], 'cmd': ['cc']})) == []
    assert profile_probe.level_probes(facts(own=KMC, ready=lambda t: False)) == []


def test_a_profile_both_the_evidence_and_the_levels_name_is_judged_once():
    levels = profile_probe.level_probes(facts(own=KMC))
    near = {'toolchain': KMC['toolchain'], 'flags': at('-O1'), 'family': 'neighbours', 'why': 'w'}
    other = {'toolchain': 'sn', 'flags': ['-O2'], 'family': 'sn272', 'why': 'w'}
    got = profile_probe.with_levels([near, other], levels)
    assert [p['family'] for p in got] == ['neighbours', 'level', 'level', 'level', 'sn272']


def entry(level, score, draft=False):
    return {'toolchain': KMC['toolchain'], 'flags': at(level), 'family': 'level', 'why': 'w', 'score': score,
            **({'draft': True} if draft else {})}


LEVEL_KEYS = {profile_probe.key(entry(level, 0)) for level in ('-O0', '-O1', '-O3')}


def test_a_level_is_closer_when_the_draft_beats_itself_though_not_the_saved_c():
    # the saved C was climbed under -O2 (145) and is worse under -O1 (450); the draft says -O1 (250 against 600)
    scores = [entry('-O1', 450), entry('-O1', 250, draft=True), entry('-O3', 300), entry('-O3', 590, draft=True)]
    lead = profile_probe.closer_level(scores, LEVEL_KEYS, 145, 600)
    assert [(e['score'], e.get('draft', False)) for e in lead] == [(250, True)] and lead[0]['flags'] == at('-O1')


def test_no_level_is_closer_when_neither_text_gains():
    scores = [entry('-O1', 450), entry('-O1', 580, draft=True)]
    assert profile_probe.closer_level(scores, LEVEL_KEYS, 145, 600) == []
    assert profile_probe.closer_level([entry('-O1', 100)], set(), 145, 600) == []  # not a level
    assert profile_probe.closer_level([entry('-O1', 100)], LEVEL_KEYS, 145, None)[0]['score'] == 100


def with_a_closer_draft(monkeypatch, *, matched=False):
    """The runner on a KMC function whose draft is closer under -O1: returns (search, climbed leads, run)."""
    from decompnet.app import deep_profiles, profile_climb
    search, _ = arrange(monkeypatch, {})
    levels = [{k: v for k, v in entry('-O1', 0).items() if k != 'score'}]
    search.net._judge_with = lambda *a: None
    monkeypatch.setattr(profile_probe, 'plan', lambda console, f: [])
    monkeypatch.setattr(profile_probe, 'level_probes', lambda f: levels)
    monkeypatch.setattr(profile_probe, 'draft_under_own', lambda *a: 600)

    def probe(search_, agent, proj, fn, source, profile, **kw):
        search_.tested += 1
        return 250 if source == 'DRAFT' else 450
    monkeypatch.setattr(deep_profiles, 'probe', probe)
    climbed = []

    def explore(search_, agent, proj, fn, leads):
        climbed.extend(leads)
        search_.tested += 1
        return matched
    monkeypatch.setattr(profile_climb, 'explore_level', explore)
    fn = {**FN, 'seed': 'DRAFT', 'best_score': 145}
    return search, climbed, lambda **kw: profile_probe.run(search, None, PROJ, fn, 'C', **kw)


def test_the_draft_is_repaired_under_the_closer_level(monkeypatch):
    search, climbed, run = with_a_closer_draft(monkeypatch)
    assert run() is False
    assert climbed == [({'toolchain': KMC['toolchain'], 'flags': at('-O1')}, 'DRAFT', 250)]
    assert 'machine draft' in search.notes[0][0] and '600 under its own settings' in search.notes[0][0]
    assert json.loads(search.stored[-1][4])['searched'] is True


def test_an_exact_search_under_the_level_is_a_match(monkeypatch):
    _, _, run = with_a_closer_draft(monkeypatch, matched=True)
    assert run() is True


def test_the_autopilot_pass_leaves_the_search_for_the_deep_permuter(monkeypatch):
    search, climbed, run = with_a_closer_draft(monkeypatch)
    assert run(climb=False) is False and not climbed
    record = json.loads(search.stored[-1][4])
    assert record['lead'] and not record['searched']
    # the Deep Permuter finds the pass finished but its level unsearched: it searches, without a second note
    monkeypatch.setattr(profile_probe, 'finished', lambda *a: record)
    assert run() is False and climbed and len(search.notes) == 1
    monkeypatch.setattr(profile_probe, 'finished', lambda *a: {**record, 'searched': True})
    climbed.clear()
    assert run() is False and not climbed


def test_on_the_demo_game_a_level_alone_finds_an_exact_profile(demo, monkeypatch):
    """Nothing in the plan: the function's own settings say -O0, and the levels alone find the -O2 it was built with."""
    from decompnet.app import project_activity
    from tests.test_consoles import _function
    net, slug, symbols = demo
    name, source = _function(net, slug, symbols, 'clamp_s32')
    proj = net.project_row(slug)
    default = net.cfg(proj)['compiler']
    wrong = {'toolchain': default['toolchain'], 'flags': [f if f != '-O2' else '-O0' for f in default['flags']]}
    fn = net._function(name, slug)
    net._update_cfg(slug, lambda cfg: cfg.setdefault('compiler_ranges', []).append(
        {'start': fn['vram'], 'end': fn['vram'] + fn['size'], **wrong}))
    agent, _ = net.local_agent('level-agent')
    net.claim(agent, slug, name)
    assert not net.attempt(agent, name, source, slug)['matched']
    net.release(agent, name, '', slug)
    proj, fn = net.project_row(slug), net._function(name, slug)
    assert profile_probe.pending(net, proj, fn)
    monkeypatch.setattr(profile_probe, 'plan', lambda console, f: [])
    monkeypatch.setattr(project_activity, 'active', lambda n, s: True)
    log = Log()
    log.check_cancel = lambda: None
    log.progress = lambda value: None
    from decompnet.app import profile_probe_autopilot
    assert profile_probe_autopilot.catch_up(net, slug, fn['id'], 2, 40, log) is True, list(log)
    assert net._function(name, slug)['status'] == 'matched'
    assert net.cfg(net.project_row(slug))['compiler'] == default


@pytest.mark.parametrize('console_id', ['n64', 'ps2', 'ps3', 'psp', 'gba'])  # (PS1 has no demo game to import)
def test_every_rom_consoles_demo_finds_its_level(console_id, tmp_path, monkeypatch):
    """On each ROM console's demo game with its real compiler: a function set to -O0 is matched at the level it was
    built with, for that function only."""
    import subprocess
    import sys

    from decompnet.app import profile_probe_autopilot, project_activity
    from decompnet.app.engine import RomNetwork
    from tests.test_consoles import ROOT, _function, _missing
    console = consoles.get(console_id)
    if missing := _missing(console):
        pytest.skip(f"{console.name}'s demo needs {', '.join(missing)}")
    folder = ROOT / 'projects' / console.demo
    key = folder / 'build' / 'demo.json'
    if not key.exists():
        subprocess.run([sys.executable, str(folder / 'build.py')], check=True)
    built = json.loads(key.read_text())
    net = RomNetwork(tmp_path / 'app.db', tmp_path)
    slug = net.import_rom(folder / 'build' / built['game'], confirmed=True, log=lambda *_: None)
    name, source = _function(net, slug, built['symbols'], 'clamp_s32')
    proj, fn = net.project_row(slug), net._function(name, slug)
    default = net.cfg(proj)['compiler']
    level = next(f for f in default['flags'] if opt_levels.LEVEL.fullmatch(f))
    wrong = {'toolchain': default['toolchain'], 'flags': [f if f != level else '-O0' for f in default['flags']]}
    net._update_cfg(slug, lambda cfg: cfg.setdefault('compiler_ranges', []).append(
        {'start': fn['vram'], 'end': fn['vram'] + fn['size'], **wrong}))
    agent, _ = net.local_agent('level-agent')
    net.claim(agent, slug, name)
    assert not net.attempt(agent, name, source, slug)['matched'], '-O0 must not match'
    net.release(agent, name, '', slug)
    monkeypatch.setattr(profile_probe, 'plan', lambda c, f: [])
    monkeypatch.setattr(project_activity, 'active', lambda n, s: True)
    log = Log()
    log.check_cancel = lambda: None
    fn = net._function(name, slug)
    assert profile_probe_autopilot.catch_up(net, slug, fn['id'], 2, 60, log) is True, list(log)
    assert net._function(name, slug)['status'] == 'matched'
    assert net.cfg(net.project_row(slug))['compiler'] == default


@pytest.mark.parametrize('exact', [True, False])
def test_the_drafts_record_arrays_are_judged_under_the_old_level(monkeypatch, exact):
    from decompnet.app import deep_profiles
    from decomprepair import global_offset_records
    plan = [{'toolchain': 't', 'flags': ['-O1'], 'family': 'level', 'why': 'w'}]
    search, seen = arrange(monkeypatch, {'-O1': 50}, plan)
    sources = []

    def judged(search_, agent, proj, fn, source, profile, **kw):
        sources.append(source)
        search_.tested += 1
        return 0 if exact and source == 'RECORDS' else 300
    monkeypatch.setattr(deep_profiles, 'probe', judged)
    monkeypatch.setattr(global_offset_records, 'variants', lambda source, name, header: [('f', 'RECORDS')])
    assert profile_probe.run(search, None, PROJ, {**FN, 'seed': 'DRAFT'}, 'C', climb=False) is exact
    assert sources[:3] == ['C', 'DRAFT', 'RECORDS']


def test_the_drafts_indexed_tables_are_judged_as_records_under_the_old_level(monkeypatch):
    from decompnet.app import deep_profiles
    from decomprepair import global_offset_records, indexed_symbol_records
    plan = [{'toolchain': 't', 'flags': ['-O1'], 'family': 'level', 'why': 'w'}]
    search, seen = arrange(monkeypatch, {'-O1': 50}, plan)
    sources = []

    def judged(search_, agent, proj, fn, source, profile, **kw):
        sources.append(source)
        search_.tested += 1
        return 0 if source == 'INDEXED' else 300
    monkeypatch.setattr(deep_profiles, 'probe', judged)
    monkeypatch.setattr(global_offset_records, 'variants', lambda source, name, header: [])
    monkeypatch.setattr(indexed_symbol_records, 'variants', lambda source, name, header, asm: [('f', 'INDEXED')])
    assert profile_probe.run(search, None, PROJ, {**FN, 'seed': 'DRAFT'}, 'C', climb=False) is True
    assert sources[:3] == ['C', 'DRAFT', 'INDEXED']


def test_the_drafts_display_list_shapes_are_judged_under_the_old_level(monkeypatch):
    from decompnet.app import deep_profiles
    from decomprepair import gbi_param_shapes, global_offset_records, indexed_symbol_records
    plan = [{'toolchain': 't', 'flags': ['-O1'], 'family': 'level', 'why': 'w'}]
    search, seen = arrange(monkeypatch, {'-O1': 50}, plan)
    sources = []

    def judged(search_, agent, proj, fn, source, profile, **kw):
        sources.append(source)
        search_.tested += 1
        return 0 if source == 'SHAPES' else 300
    monkeypatch.setattr(deep_profiles, 'probe', judged)
    monkeypatch.setattr(global_offset_records, 'variants', lambda source, name, header: [])
    monkeypatch.setattr(indexed_symbol_records, 'variants', lambda source, name, header, asm: [])
    monkeypatch.setattr(gbi_param_shapes, 'variants', lambda source, name, header: [('f', 'SHAPES')])
    assert profile_probe.run(search, None, PROJ, {**FN, 'seed': 'DRAFT'}, 'C', climb=False) is True
    assert sources[:3] == ['C', 'DRAFT', 'SHAPES']


# lw $a3,0($a0); lui $a2,0x800E; addiu $a2,$a2,-0x2D10; lhu $v1,0($a2); lhu $v0,4($a2); lhu $v0,2($a2); jr $ra; nop
HELD_ADDRESS = [0x8C870000, 0x3C06800E, 0x24C6D2F0, 0x94C30000, 0x94C20004, 0x94C20002, 0x03E00008, 0]


def test_offsets_read_off_a_held_symbol_address_point_to_force_addr():
    assert evidence.reads_through_held_address(HELD_ADDRESS)
    own = {'toolchain': 'gcc-2.7.2-kmc', 'flags': ['-G0', '-mips3', '-O2']}
    planned = [p for p in profile_probe.mips_gcc(facts(own, words=HELD_ADDRESS)) if p['family'] == 'force_addr']
    assert [p['flags'] for p in planned] == [['-G0', '-mips3', '-O2', '-fforce-addr'],
                                             ['-G0', '-mips3', '-O1', '-fforce-addr']]


def test_one_offset_or_a_redefined_register_is_no_force_addr_evidence():
    one = HELD_ADDRESS[:5] + HELD_ADDRESS[6:]
    reloaded = [*HELD_ADDRESS[:4], 0x8C860000, *HELD_ADDRESS[4:]]  # lw $a2,0($a0) before the offsets
    assert not evidence.reads_through_held_address(one)
    assert not evidence.reads_through_held_address(reloaded)


def test_the_drafts_float_arguments_and_switch_width_are_one_child():
    draft = '''M2C_UNK g(s32, M2C_UNK);

void f(s32 arg0) {
    u32 temp = arg0 & 0xFFFF;
    switch (temp) {
    case 1:
        g(0, 0x42B40000);
        return;
    case 2:
        g(1, 0x43870000);
        /* fallthrough */
    default:
        return;
    }
}
'''
    asm = 'andi $a0, $a0, 0xFFFF\nsltiu $v0, $a0, 0x3\n'
    [(family, child)] = profile_probe.draft_constants(draft, 'f', facts(asm=asm), ['-mgp32', '-O1'])
    assert family == 'draft_constants'
    assert 'g(0, 90.0f)' in child and 'g(1, 270.0f)' in child and 'case 0:' in child
    assert profile_probe.draft_constants('void f(void) {}', 'f', facts(asm=asm), ['-mgp32']) == []


def test_the_drafts_unsigned_conversions_are_written_back_with_the_constants():
    draft = 'void f(s32 a) {\n    f64 d;\n    s32 v = a & 0x10;\n    d = (f64) v;\n    if (v < 0) {\n        d += 4294967296.0;\n    }\n    g(d);\n}\n'
    [(_, child)] = profile_probe.draft_constants(draft, 'f', facts(), ['-mgp32', '-O1'])
    assert 'd = (f64) (u32) v;' in child and '4294967296' not in child


# --- an SN assembler's `$at` address on a GNU-as pack ---------------------------------------------------------------

LUI_AT_HI = 0x3C010000 | 0x8025            # lui $at, %hi(X)
ADDU_AT_S0 = 0x00300821                    # addu $at, $at, $s0
LBU_V1_AT = (0x24 << 26) | (1 << 21) | (3 << 16) | 0x8110   # lbu $v1, %lo(X)($at)
LUI_V1 = 0x3C030000 | 0x8025               # lui $v1, %hi(X)
ADDU_V1_S0 = 0x00701821                    # addu $v1, $v1, $s0
LBU_V1_V1 = (0x24 << 26) | (3 << 21) | (3 << 16) | 0x8110
KMC_O1 = {'toolchain': 'gcc-2.7.2-kmc', 'flags': '-G0 -mips3 -mgp32 -mfp32 -O1 -g'.split()}


def test_a_load_through_at_with_a_free_destination_is_the_sn_assemblers():
    assert evidence.word_load_through_at([LUI_AT_HI, ADDU_AT_S0, LBU_V1_AT]) is True
    # GNU as builds the address in the destination itself
    assert evidence.word_load_through_at([LUI_V1, ADDU_V1_S0, LBU_V1_V1]) is False
    # the destination is the base: GNU as has to use `$at` too
    same = (0x24 << 26) | (1 << 21) | (16 << 16) | 0x8110      # lbu $s0, %lo(X)($at)
    assert evidence.word_load_through_at([LUI_AT_HI, ADDU_AT_S0, same]) is False
    # a store through `$at` (either assembler) and a float load (always `$at`) say nothing
    store = (0x28 << 26) | (1 << 21) | 0x8110                  # sb $zero, %lo(X)($at)
    assert evidence.word_load_through_at([LUI_AT_HI, ADDU_AT_S0, store]) is False
    assert evidence.word_load_through_at([LUI_AT_HI, ADDU_AT_S0, LWC1_AT]) is False


def test_a_kmc_function_with_the_sn_assemblers_load_leads_with_the_sn_packs_under_its_own_flags():
    words = [LUI_AT_HI, ADDU_AT_S0, LBU_V1_AT, JR, NOP]
    plan = profile_probe.plan(N64, facts(own=KMC_O1, words=words))
    own_flags = ' '.join(KMC_O1['flags'])
    assert keys(plan)[:2] == [('sn-n64-272-0001-as0004', own_flags, 'sn_assembler'),
                              ('gcc-2.8.1-pm-sn-as', own_flags, 'sn_assembler')]
    on_281 = profile_probe.plan(N64, facts(own={'toolchain': 'gcc-2.8.1-pm', 'flags': ['-O2']}, words=words))
    assert [p['toolchain'] for p in on_281 if p['family'] == 'sn_assembler'] == ['gcc-2.8.1-pm-sn-as',
                                                                               'sn-n64-272-0001-as0004']


def test_the_sn_assembler_probe_needs_a_gnu_as_pack_and_the_tell():
    words = [LUI_AT_HI, ADDU_AT_S0, LBU_V1_AT, JR, NOP]
    for own in (SN, {'toolchain': 'gcc-2.8.1-pm-sn-as', 'flags': ['-O1']}, {'toolchain': 'ido-7.1', 'flags': ['-O2']}):
        assert all(p['family'] != 'sn_assembler' for p in profile_probe.plan(N64, facts(own=own, words=words))), own
    gnu = [LUI_V1, ADDU_AT_S0 & 0 | ADDU_V1_S0, LBU_V1_V1, JR, NOP]
    assert all(p['family'] != 'sn_assembler' for p in profile_probe.plan(N64, facts(own=KMC_O1, words=gnu)))


def test_complete_draft_externs_supplies_undeclared_globals_and_symbol_types():
    draft = (
        '#ifndef M2C_DEFINES\n#define M2C_DEFINES\ntypedef s32 M2C_UNK;\n#endif\n'
        'u8 f(u8 arg0) {\n'
        '    u8 local_a;\n'
        '    D_801C746C = -1;\n'
        '    local_a = D_801C7084[arg0];\n'
        '    if (*trackInfo == 3 && knownGlobal == 1) {\n'
        '        return helperCall(local_a, untypedSym);\n'
        '    }\n'
        '    return 0;\n'
        '}\n'
    )
    header = 'typedef unsigned char u8;\ntypedef int s32;\ntypedef u8 ModeByte;\nextern u8 knownGlobal;\n'

    class SymStore:
        def all(self, sql, *params):
            return [
                {'name': 'trackInfo', 'c_type': 'ModeByte *'},
                {'name': 'untypedSym', 'c_type': ''},
            ]

    net = SimpleNamespace(project_store=lambda pid: SymStore())
    completed = profile_probe.complete_draft_externs(net, {'id': 1}, {'name': 'f'}, draft, header)
    assert 'extern M2C_UNK D_801C746C;' in completed
    assert 'extern u8 D_801C7084[];' in completed
    assert 'extern ModeByte *trackInfo;' in completed
    assert 'extern M2C_UNK untypedSym;' in completed
    assert 'knownGlobal;' not in completed.split('u8 f(')[0]
    assert 'helperCall' not in completed.split('u8 f(')[0]
    assert 'local_a' not in completed.split('u8 f(')[0]


def test_clean_rewrite_and_kept_attempt_propagate_their_own_source_into_level_climb(monkeypatch):
    from decompnet.app import deep_profiles, profile_attempts, profile_climb
    from decomprepair import clean_rewrite

    search, _ = arrange(monkeypatch, {})
    levels = [{k: v for k, v in entry('-O1', 0).items() if k != 'score'}]
    search.net._judge_with = lambda *a: None
    monkeypatch.setattr(profile_probe, 'plan', lambda console, f: [])
    monkeypatch.setattr(profile_probe, 'level_probes', lambda f: levels)
    monkeypatch.setattr(profile_probe, 'draft_under_own', lambda *a: 800)
    monkeypatch.setattr(clean_rewrite, 'variants', lambda text, name, header='': [('clean_rewrite', 'CLEAN_DRAFT')])
    monkeypatch.setattr(profile_attempts, 'closer', lambda net, proj, fn: {
        'toolchain': KMC['toolchain'], 'flags': at('-O1'), 'source': 'KEPT_O1', 'score': 40,
    })

    scores_by_src = {'C': 500, 'DRAFT': 350, 'CLEAN_DRAFT': 90, 'KEPT_O1': 40}

    def probe(search_, agent, proj, fn, source, profile, **kw):
        search_.tested += 1
        return scores_by_src.get(source, 999)

    monkeypatch.setattr(deep_profiles, 'probe', probe)
    climbed = []
    monkeypatch.setattr(profile_climb, 'explore_level', lambda s, a, p, f, leads: (climbed.extend(leads), True)[1])
    fn = {**FN, 'seed': 'DRAFT', 'best_score': 200}
    assert profile_probe.run(search, None, PROJ, fn, 'C') is True
    assert [(src, sc) for _, src, sc in climbed] == [('KEPT_O1', 40), ('CLEAN_DRAFT', 90), ('DRAFT', 350)]
    stored_probes = json.loads(search.stored[-1][4])['probes']
    assert all('source' not in p for p in stored_probes)


def test_a_neighbour_vote_that_forms_after_a_pass_makes_a_new_marker(monkeypatch):
    # a function probed before its neighbours matched with -g has no record under their vote: it is probed once more
    from decompnet.app import agent_tokens, profile_detection
    monkeypatch.setattr(agent_tokens, 'target_scope', lambda *a: 'scope')
    with_g = ('sn-n64-281', (*SN['flags'], '-g'))
    net = SimpleNamespace(cfg=lambda proj: {})
    votes = {'now': (Counter(), 0)}
    monkeypatch.setattr(profile_detection, 'neighbours', lambda *a: votes['now'])
    assert profile_probe.neighbour_lead(net, PROJ, FN, SN) is None
    before = profile_probe.marker_key(net, FN, 'C', SN, profile_probe.neighbour_lead(net, PROJ, FN, SN))
    assert before == profile_probe.marker_key(net, FN, 'C', SN)  # (no vote: the marker is what it was)
    votes['now'] = (Counter({with_g: 7, key_of(SN): 1}), 8)
    assert profile_probe.neighbour_lead(net, PROJ, FN, SN) == with_g
    after = profile_probe.marker_key(net, FN, 'C', SN, with_g)
    assert after != before
    votes['now'] = (Counter({with_g: 2, key_of(SN): 6}), 8)  # a weak vote, or the function's own, changes nothing
    assert profile_probe.neighbour_lead(net, PROJ, FN, SN) is None


def key_of(profile):
    return profile['toolchain'], tuple(profile['flags'])


# --- adopting the neighbours' profile ---------------------------------------------------------------------------------

NEIGHBOURS = [{'toolchain': 'kmc', 'flags': ['-g'], 'family': 'neighbours', 'why': '9 of its 10 nearest matched neighbours were built with it'},
              {'toolchain': 't', 'flags': ['-b'], 'family': 'sn272', 'why': 'w'}]


def adopting(monkeypatch, scores, *, rom_offset=0x1000, auto=True, refuse=None, plan=NEIGHBOURS, limit=20):
    search, seen = arrange(monkeypatch, scores, plan=plan, limit=limit)
    applied = []
    from decompnet.app import profile_climb
    search.climbed = []

    def explore(search_, agent, proj, fn, leads):  # (a profile left unadopted is searched under: recorded, not run)
        search_.climbed.extend(leads)
        return False
    monkeypatch.setattr(profile_climb, 'explore_level', explore)
    current = {**FN, 'rom_offset': rom_offset}

    def apply(slug, name, toolchain, flags, **kw):
        if refuse:
            from decompnet.network import NetworkError
            raise NetworkError(refuse)
        applied.append((name, toolchain, flags, kw))
        return {'score': scores[flags[0]], 'matched': False}
    search.net._function = lambda name, slug: current
    search.net.project_row = lambda slug: PROJ
    search.net.auto_adjusts = lambda proj: auto
    search.net.apply_function_compiler = apply
    return search, applied


def test_a_closer_neighbour_profile_is_applied_to_that_function_only(monkeypatch):
    search, applied = adopting(monkeypatch, {'-g': 200, '-b': None})
    assert profile_probe.run(search, None, PROJ, FN, 'C') is False
    assert applied == [('f', 'kmc', ['-g'], {})]  # apply_function_compiler: one function's profile, never a range
    record = json.loads(search.stored[-1][4])
    assert record['adopted'] == {'toolchain': 'kmc', 'flags': ['-g'], 'from': 380, 'score': 200, 'matched': False}
    assert len(search.notes) == 1 and 'now builds with it' in search.notes[0][0] and 'undo' in search.notes[0][0]


@pytest.mark.parametrize('score', [380, 500])
def test_a_neighbour_profile_that_is_not_strictly_better_is_not_applied(monkeypatch, score):
    search, applied = adopting(monkeypatch, {'-g': score, '-b': None})
    profile_probe.run(search, None, PROJ, FN, 'C')
    assert not applied


def test_only_the_neighbours_vote_is_adopted_not_another_rules_profile(monkeypatch):
    plan = [{**NEIGHBOURS[1], 'flags': ['-g']}]
    search, applied = adopting(monkeypatch, {'-g': 20}, plan=plan)
    profile_probe.run(search, None, PROJ, FN, 'C')
    assert not applied and search.notes and 'Nothing was changed' in search.notes[0][0]


def test_a_draft_that_is_closer_under_the_neighbours_profile_is_not_adopted_for_the_saved_c():
    scores = [{**NEIGHBOURS[0], 'score': 100, 'draft': True}, {**NEIGHBOURS[0], 'score': 400}]
    assert profile_probe.adoption(scores, 380) is None
    assert profile_probe.adoption([{**NEIGHBOURS[0], 'score': 300}], None) is None


@pytest.mark.parametrize('kw', [{'rom_offset': None}, {'auto': False}, {'limit': 3}])
def test_no_rom_position_no_automatic_changes_or_no_allowance_applies_nothing(monkeypatch, kw):
    search, applied = adopting(monkeypatch, {'-g': 200, '-b': None}, **kw)
    profile_probe.run(search, None, PROJ, FN, 'C')
    assert not applied


def test_an_unadopted_closer_neighbour_profile_is_searched_under(monkeypatch):
    """A project that leaves compiler changes to review: the neighbours' profile was only noted, never searched (an N64
    setter at 260 was 200 under its SN neighbours' profile and one repair from exact there)."""
    search, applied = adopting(monkeypatch, {'-g': 200, '-b': None}, auto=False)
    assert profile_probe.run(search, None, PROJ, FN, 'C') is False
    assert not applied and search.climbed == [({'toolchain': 'kmc', 'flags': ['-g']}, 'C', 200)]
    assert json.loads(search.stored[-1][4])['lead']
    # not closer (more than NOTE_AT of the own score): only the note, no search
    search, applied = adopting(monkeypatch, {'-g': 370, '-b': None}, auto=False)
    profile_probe.run(search, None, PROJ, FN, 'C')
    assert not search.climbed


def test_a_refused_apply_leaves_the_note_and_the_settings(monkeypatch):
    search, applied = adopting(monkeypatch, {'-g': 200, '-b': None}, refuse='This function is being worked on.')
    profile_probe.run(search, None, PROJ, FN, 'C')
    assert not applied and any('being worked on' in line for line in search.log)
    assert search.notes and 'Nothing was changed' in search.notes[0][0]


DIV_A0_A1 = 0x0085001A    # div $zero, $a0, $a1
DIVU_A0_A1 = 0x0085001B   # divu $zero, $a0, $a1
MFLO_V0 = 0x00001012
BNEZ_A1 = 0x14A00002      # bnez $a1, +2
BREAK_7 = 0x0007000D


def test_a_division_without_its_break_is_one_built_without_the_checks():
    assert evidence.divides_without_traps([DIV_A0_A1, MFLO_V0, JR, NOP]) is True
    assert evidence.divides_without_traps([DIVU_A0_A1, MFLO_V0, JR, NOP]) is True
    # asn64's expansion (div; bnez; nop; break 7) and GNU as's (bnez; div; break 7)
    assert evidence.divides_without_traps([DIV_A0_A1, BNEZ_A1, NOP, BREAK_7, MFLO_V0, JR, NOP]) is False
    assert evidence.divides_without_traps([BNEZ_A1, DIVU_A0_A1, BREAK_7, MFLO_V0, JR, NOP]) is False
    assert evidence.divides_without_traps([MFLO_V0, JR, NOP]) is False


def test_an_sn_function_dividing_bare_leads_with_the_drivers_option():
    words = [DIV_A0_A1, MFLO_V0, JR, NOP]
    plan = profile_probe.plan(N64, facts(words=words))
    own_flags = ' '.join(SN['flags'])
    assert keys(plan)[0] == ('sn-n64-281', own_flags + ' -mno-check-zero-division', 'no_divide_checks')
    # the SN 2.7.2 packs an epilogue points to get it too: none of them divides bare without it
    nop_end = [DIV_A0_A1, MFLO_V0, 0x8FBF0014, ADDIU_SP, JR, NOP]
    for item in profile_probe.plan(N64, facts(words=nop_end)):
        if item['family'] == 'sn272':
            assert item['flags'][-1] == '-mno-check-zero-division'
    # checked divisions, a function already built with it, and a pack the driver doesn't write for say nothing
    checked = [DIV_A0_A1, BNEZ_A1, NOP, BREAK_7, MFLO_V0, JR, NOP]
    assert all('no_divide' not in p['family'] for p in profile_probe.plan(N64, facts(words=checked)))
    built = dict(SN, flags=[*SN['flags'], '-mno-check-zero-division'])
    assert all('no_divide' not in p['family'] for p in profile_probe.plan(N64, facts(own=built, words=words)))
    for own in (KMC_O1, {'toolchain': 'sn-n64-272-970404', 'flags': ['-O2']}, {'toolchain': 'gcc-2.8.1-pm-sn-as', 'flags': ['-O2']}):
        plan = profile_probe.plan(N64, facts(own=own, words=words))
        assert all('-mno-check-zero-division' not in p['flags'] for p in plan), own


def test_an_sn272_function_dividing_bare_also_tries_the_other_272_builds_with_the_option():
    # a sprite drawer saved under 0004 was exact only under 0006 with -mno-check-zero-division
    words = [DIV_A0_A1, MFLO_V0, JR, NOP]
    own = {'toolchain': 'sn-n64-272-0004', 'flags': ['-G0', '-mips3', '-O2', '-mgas', '-meb', '-mhard-float']}
    plan = profile_probe.plan(N64, facts(own=own, words=words))
    flags = ' '.join(own['flags']) + ' -mno-check-zero-division'
    assert keys(plan)[:3] == [('sn-n64-272-0004', flags, 'no_divide_checks'),
                              ('sn-n64-272-0006', flags, 'no_divide_checks_sn272'),
                              ('sn-n64-272-0001', flags, 'no_divide_checks_sn272')]
    # an SN 2.8.1 function gets no 2.7.2 builds from this rule
    assert all(p['family'] != 'no_divide_checks_sn272' for p in profile_probe.plan(N64, facts(words=words)))


def test_a_closer_project_profile_is_searched_under_like_a_level(monkeypatch):
    # an IDO 7.1 game with 90 functions proven under 5.3: the saved C scores 5 there against 215 under its own settings,
    # which was only noted; the climb now repairs it under 5.3
    from decompnet.app import deep_profiles, profile_climb
    search, _ = arrange(monkeypatch, {})
    other = {'toolchain': 'ido-5.3', 'flags': ['-O2', '-mips2'], 'family': 'project', 'why': '90 functions'}
    search.net._judge_with = lambda *a: None
    monkeypatch.setattr(profile_probe, 'plan', lambda console, f: [other])
    monkeypatch.setattr(profile_probe, 'level_probes', lambda f: [])

    def probe(search_, agent, proj, fn, source, profile, **kw):
        search_.tested += 1
        return 5
    monkeypatch.setattr(deep_profiles, 'probe', probe)
    climbed = []

    def explore(search_, agent, proj, fn, leads):
        climbed.extend(leads)
        search_.tested += 1
        return False
    monkeypatch.setattr(profile_climb, 'explore_level', explore)
    assert profile_probe.run(search, None, PROJ, {**FN, 'best_score': 215}, 'C') is False
    assert [(p['toolchain'], s) for p, _, s in climbed] == [('ido-5.3', 5)]
    assert json.loads(search.stored[-1][4])['searched'] is True


def test_a_closer_profile_of_an_unsearched_family_is_only_noted():
    planned = [{'toolchain': 'gcc', 'flags': ['-mfp32'], 'family': 'fp'},
               {'toolchain': 'ido-5.3', 'flags': ['-O2'], 'family': 'project'}]
    assert profile_probe.climb_keys(planned, []) == {profile_probe.key(planned[1])}


def test_a_function_moved_to_a_gcc_is_searched_under_its_projects_g3():
    # a 10-instruction getter of an IDO game kept a GCC profile at 415; its draft was 110 under the project's -g3 -O1 and
    # exact one repair later, but that profile was only noted
    ido = {'toolchain': 'ido-7.1', 'flags': ['-O2', '-mips1']}
    planned = profile_probe.project_default(facts(own=KMC, default=ido))
    o1 = next(p for p in planned if '-g3' in p['flags'] and '-O1' in p['flags'])
    keys = profile_probe.climb_keys(planned, [])
    assert profile_probe.key(o1) in keys
    lead = profile_probe.closer_level([{**o1, 'score': 110, 'draft': True}], keys, 415, 900)
    assert [(e['score'], e['toolchain'], '-g3' in e['flags']) for e in lead] == [(110, 'ido-7.1', True)]


DADDU_S1_A0 = 0x0080882D  # daddu $s1, $a0, $zero: `move` as GCC 2.8.1's GNU as writes it
ADDU_S1_A0 = 0x00808821  # addu $s1, $a0, $zero: as KMC GCC 2.7.2's GNU as 2.6 writes it under -mgp32
DADDU_V0_A0_A1 = 0x0085102D  # daddu $v0, $a0, $a1: a real 64-bit add, no move


def test_moves_written_as_daddu_are_another_assemblers():
    assert evidence.moves_with_daddu([DADDU_S1_A0, JR, NOP]) is True
    assert evidence.moves_with_daddu([ADDU_S1_A0, JR, NOP]) is False
    assert evidence.moves_with_daddu([DADDU_S1_A0, ADDU_S1_A0]) is False  # both forms: not the tell
    assert evidence.moves_with_daddu([DADDU_V0_A0_A1, JR, NOP]) is False


def test_a_kmc_function_whose_moves_are_daddu_leads_with_gcc_281_under_its_own_flags():
    """Two KMC games had 9,047 open functions copying registers with daddu and no match among them; their saved C was
    exact under gcc-2.8.1-pm with the function's own flags (585 of one game's 2,615 open functions)."""
    plan = profile_probe.plan(N64, facts(own=KMC_O1, words=[DADDU_S1_A0, JR, NOP]))
    first = plan[0]
    assert (first['toolchain'], first['flags'], first['family'], first.get('lead')) == (
        'gcc-2.8.1-pm', list(KMC_O1['flags']), 'gcc281_assembler', True)
    assert all(p['family'] != 'gcc281_assembler'
               for p in profile_probe.plan(N64, facts(own=KMC_O1, words=[ADDU_S1_A0, JR, NOP])))
    assert all(p['family'] != 'gcc281_assembler'
               for p in profile_probe.plan(N64, facts(own=SN, words=[DADDU_S1_A0, JR, NOP])))


@pytest.mark.parametrize('words,judged', [([LW_T0, USE_T0], True), ([], False)])
def test_a_kept_attempt_is_judged_under_the_instruction_set_the_target_shows(monkeypatch, words, judged):
    """Kept at 480 under `-O2 -mips1`, exact unchanged under `-O2 -mips2`: the only levels planned for that target."""
    plan = [{'toolchain': 'ido-5.3', 'flags': ['-O2', '-mips2'], 'family': 'level', 'why': 'w'}]
    search, _ = arrange(monkeypatch, {}, plan=plan)
    monkeypatch.setattr(profile_probe, 'gather', lambda *a: facts(own={'toolchain': 'ido-5.3', 'flags': ['-O1', '-mips1']},
                                                                  words=words))
    monkeypatch.setattr(profile_probe, '_kept_profile_attempt',
                        lambda *a: {'toolchain': 'ido-5.3', 'flags': ['-O2', '-mips1'], 'source': 'KEPT', 'score': 480})
    asked = []
    from decompnet.app import deep_profiles

    def probe(search_, agent, proj, fn, source, profile, **kw):
        search_.tested += 1
        asked.append((source, profile['flags']))
        return 300  # (not under half the saved best: nothing to adopt)
    monkeypatch.setattr(deep_profiles, 'probe', probe)
    profile_probe.run(search, None, PROJ, FN, 'C', climb=False)
    assert (('KEPT', ['-O2', '-mips2']) in asked) is judged


def test_only_a_function_whose_kept_attempt_names_the_other_instruction_set_is_probed_again(monkeypatch):
    net = SimpleNamespace(cfg=lambda proj: {})
    monkeypatch.setattr(profile_probe, 'neighbour_lead', lambda *a: None)
    fn = {**FN, 'vram': 0x80000400, 'target': struct.pack('>2I', LW_T0, USE_T0)}
    for flags, lead in ((['-O2', '-mips1'], (None, 'kept isa')), (['-O2', '-mips2'], None)):
        monkeypatch.setattr(profile_probe, '_kept_profile_attempt',
                            lambda *a, flags=flags: {'toolchain': 'ido-5.3', 'flags': flags, 'source': 'K', 'score': 1})
        assert profile_probe.marker_lead(net, PROJ, fn, {'toolchain': 't', 'flags': []}) == lead


def test_a_mips3_ido_profile_is_tried_at_mips2_when_no_instruction_is_64_bit():
    """A display-list drawer stood at 9,350 under its range's -mips3 and was exact at -mips2."""
    from decompnet.app import opt_levels
    flags = ['-O2', '-mips3', '-32']
    bnel = 0x55000002
    assert opt_levels.ido_unshown_isa('ido-5.3', flags, [bnel, 0]) == ['-O2', '-mips2', '-32']
    for wide in (0xDFBF0000, 0x0008403C, 0x44230000):  # ld, dsll32, dmfc1
        assert opt_levels.ido_unshown_isa('ido-5.3', flags, [bnel, wide]) is None
    assert opt_levels.ido_unshown_isa('gcc-2.7.2-kmc', flags, [bnel, 0]) is None
    assert opt_levels.ido_isa('ido-5.3', flags, [bnel, 0]) is None


def test_a_level_far_closer_than_the_saved_best_is_adopted_for_the_saved_c():
    level = {'toolchain': 'ido-5.3', 'flags': ['-O2', '-mips2'], 'family': 'level', 'why': 'w'}
    scores = [{**level, 'score': 17952}, {**level, 'score': 1840, 'source': 'kept', 'kept': True}]
    assert profile_probe.adoption(scores, 23873) == scores[0]
    assert profile_probe.adoption([{**level, 'score': 17952}], 23873) is None  # not far enough closer
    assert profile_probe.adoption([{**level, 'score': 30000}, scores[1]], 23873) is None  # the saved C is no better
