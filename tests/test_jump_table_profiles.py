"""The IDO profiles that table four cases, probed with the C that drops the label forcing a table under stock IDO."""
from types import SimpleNamespace

from decompnet.app import deep_profile_sweep as sweep
from decompnet.app import jump_table_profiles as jt

# (an IDO game's 4-entry table: `addiu r, x, -2; sltiu $at, r, 4`, then the table load and `jr`)
TABLE4 = """glabel func_8028CB5C
    /* 5D470 8028CB80 860E0008 */  lh         $t6, 0x8($s0)
    /* 5D474 8028CB84 25CFFFFE */  addiu      $t7, $t6, -0x2
    /* 5D478 8028CB88 2DE10004 */  sltiu      $at, $t7, 0x4
    /* 5D47C 8028CB8C 10200028 */  beqz       $at, .L8028CC30
    /* 5D480 8028CB90 000F7880 */   sll       $t7, $t7, 2
    /* 5D484 8028CB94 3C018034 */  lui        $at, %hi(jtbl_8033EDC0)
    /* 5D488 8028CB98 002F0821 */  addu       $at, $at, $t7
    /* 5D48C 8028CB9C 8C2FEDC0 */  lw         $t7, %lo(jtbl_8033EDC0)($at)
    /* 5D490 8028CBA0 01E00008 */  jr         $t7
    /* 5D494 8028CBA4 00000000 */   nop
"""

SOURCE = """void f(s32 x) {
    switch (x) {
    case 2:
        a();
        break;
    case 3:
        b();
        break;
    case 4:
        c();
        break;
    case 5:
        d();
        break;
    case 6:
    default:
        e();
        break;
    }
}
"""

PROJ = {'arch': 'mips'}
FN = {'vram': 0x100, 'rom_offset': 1, 'name': 'f', 'asm': TABLE4, 'best_source': SOURCE}


def test_a_four_entry_table_is_read_from_the_guard_and_the_jump():
    assert jt.four_case_table(TABLE4)
    assert not jt.four_case_table(TABLE4.replace('$t7, 0x4', '$t7, 0x5'))
    # (a bound of 4 that is a compare, not a table: the function returns through $ra)
    assert not jt.four_case_table(TABLE4.replace('jr         $t7', 'jr         $ra'))
    assert not jt.four_case_table('')


def test_the_tables4_profile_of_the_functions_own_ido_version_comes_first():
    flags = ['-O2', '-mips2']
    assert jt.profiles({'toolchain': 'ido-5.3', 'flags': flags}) == [
        {'toolchain': 'ido-5.3-tables4', 'flags': flags}, {'toolchain': 'ido-6.0-tables4', 'flags': flags}]
    assert [p['toolchain'] for p in jt.profiles({'toolchain': 'ido-7.1', 'flags': flags})] == ['ido-5.3-tables4',
                                                                                              'ido-6.0-tables4']
    assert [p['toolchain'] for p in jt.profiles({'toolchain': 'ido-6.0', 'flags': flags})][0] == 'ido-6.0-tables4'
    assert jt.profiles({'toolchain': 'ido-5.3-tables4', 'flags': flags}) == []
    assert jt.profiles({'toolchain': 'gcc-2.7.2-kmc', 'flags': flags}) == []


def test_the_label_stacked_on_default_is_dropped_and_the_saved_c_kept(monkeypatch):
    monkeypatch.setattr(sweep, '_ready', lambda tid: True)
    pairs = jt.pairs(PROJ, FN, {'toolchain': 'ido-5.3', 'flags': ['-O2']})
    texts = [text for profile, text in pairs if profile['toolchain'] == 'ido-5.3-tables4']
    assert texts[-1] == SOURCE  # the saved C under the profile, last
    assert any('case 6:' not in text and 'default:' in text for text in texts[:-1])
    assert [p['toolchain'] for p, _ in pairs][0] == 'ido-5.3-tables4'


def test_no_pairs_without_a_four_entry_table_or_an_installed_profile(monkeypatch):
    monkeypatch.setattr(sweep, '_ready', lambda tid: True)
    own = {'toolchain': 'ido-5.3', 'flags': ['-O2']}
    assert jt.pairs(PROJ, {**FN, 'asm': TABLE4.replace('0x4', '0x5')}, own) == []
    assert jt.pairs({'arch': 'x86'}, FN, own) == []
    monkeypatch.setattr(sweep, '_ready', lambda tid: tid != 'ido-6.0-tables4')
    assert {p['toolchain'] for p, _ in jt.pairs(PROJ, FN, own)} == {'ido-5.3-tables4'}


def test_the_profile_sweep_probes_the_pairs_before_the_other_profiles(monkeypatch):
    """Three functions of one IDO game sat at 150-305 with only the table's size wrong: neither tables4 profile is
    automatic, so no sweep had tried one, and the dropped label scores worse alone under stock IDO."""
    monkeypatch.setattr(sweep, '_ready', lambda tid: True)
    cfg = {'compiler': {'toolchain': 'ido-5.3', 'flags': ['-O2']}}
    net = SimpleNamespace(cfg=lambda p: cfg, compiler_profile_usage=lambda p: [
        {'toolchain': 'ido-5.3', 'flags': ['-O2'], 'matched': 3}, {'toolchain': 'ido-7.1', 'flags': ['-O2'], 'matched': 1}])
    seen = []

    def probe(s, a, p, f, src, profile):
        seen.append((profile['toolchain'], src))
        return 0 if profile['toolchain'] == 'ido-5.3-tables4' and 'case 6:' not in src else None
    monkeypatch.setattr(sweep.deep_profiles, 'probe', probe)
    logs = []
    search = SimpleNamespace(net=net, phase='x', log=logs.append, check=lambda: None, limit=20, tested=0)
    assert sweep.run(search, None, PROJ, {**FN, 'best_score': 900}, SOURCE) is True
    assert seen[0][0] == 'ido-5.3-tables4' and 'ido-7.1' not in [t for t, _ in seen]
    assert any('four-entry jump table' in line for line in logs)
