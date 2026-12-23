"""Repair families read the target's assembly under the names the C uses."""
from types import SimpleNamespace

from decompnet import consoles
from decompnet.app import draft_repairs, library_registry, repair_asm, similar_matches
from decomprepair import registry


class Net:
    def rename_tokens(self, proj, token):
        return {'func_8005BB50': 'sprintf', 'func_80001000': 'strcmp', 'D_8006DF60': 'sBusy'}.get(token, token)


ASM = '''jal        func_8005BB50
 jal        func_80001000
 lw         $v0, %lo(D_8006DF60)($v0)
 jal        func_80045398
'''


def test_names_the_source_uses():
    out = repair_asm.current(Net(), {}, ASM, 'void f(void) { sprintf(b); func_80001000(); sBusy = 0; func_80045398(); }')
    assert 'jal        sprintf' in out and '%lo(sBusy)' in out
    assert 'jal        func_80001000' in out and 'jal        func_80045398' in out  # the C's own spelling stays


def test_unchanged_without_names_or_a_reader():
    assert repair_asm.current(Net(), {}, ASM, 'void f(void) {}') == ASM
    assert repair_asm.current(object(), {}, ASM, 'sprintf') == ASM
    assert repair_asm.current(Net(), {}, '', 'sprintf') == ''


def test_renames_are_only_the_renamed_names_and_apply_follows_the_source():
    names = repair_asm.renames(Net(), {}, ASM)
    assert names == {'func_8005BB50': 'sprintf', 'func_80001000': 'strcmp', 'D_8006DF60': 'sBusy'}
    assert 'jal        strcmp' in repair_asm.apply(ASM, names, 'strcmp(a, b);')
    assert repair_asm.apply(ASM, {}, 'strcmp') == ASM


class GbaNet:
    """A GBA project's console and symbols: `_call_via_r1` is the thunk at 0x08000148."""

    def console(self, proj):
        return consoles.get(proj['platform'])

    def symbols(self, project_id):
        return SimpleNamespace(name_at=lambda address: ('_call_via_r1', 0) if address == 0x08000148 else ('x', 1))


GBA = {'id': 1, 'platform': 'gba'}
# a call to a label luvdis made no function of, and a tested callback called through the thunk
STORED = ('f:\n\tpush {r4, lr}\n\tadds r4, r0, #0\n\tldr r2, _08000018 @ =0x03000000\n\tmovs r1, #0\n\tstr r1, [r2]\n\tbl _0801FFA4\n'
          '\tldr r1, [r4]\n\tcmp r1, #0\n\tbeq _08000014\n\tbl sub_08000148\n_08000014:\n\tpop {r0}\n\tbx r0\n'
          '_08000018: .4byte 0x03000000\n')


def test_a_source_drafted_with_the_respelled_calls_reads_them():
    source = 'void f(void) { *(s32 *) 0x03000000 = 0; sub_0801FFA4(); cb(); }'
    out = repair_asm.current(GbaNet(), GBA, STORED, source)
    assert 'bl sub_0801FFA4\n' in out and 'bl _call_via_r1\n' in out
    assert out == consoles.get('gba').draft_call_names(STORED, GbaNet().symbols(1).name_at)
    assert repair_asm.current(GbaNet(), {'id': 1, 'platform': 'n64'}, STORED, source) == STORED


def test_a_source_that_still_calls_a_stored_name_keeps_it():
    out = repair_asm.current(GbaNet(), GBA, STORED, 'void f(void) { _0801FFA4(); sub_08000148(); }')
    assert out == STORED
    # one call at a time: the thunk's old spelling stays while the bare label is taken up
    out = repair_asm.current(GbaNet(), GBA, STORED, 'void f(void) { sub_0801FFA4(); sub_08000148(); }')
    assert 'bl sub_0801FFA4\n' in out and 'bl sub_08000148\n' in out


def test_call_families_find_the_calls_under_the_sources_names():
    """The stored `bl _0801FFA4` gave arm_untouched_param_argument nothing for a draft that calls `sub_0801FFA4`, and
    the thunk's own name would take arm_call_veneer_indirect's children from a saved draft that calls `sub_X`."""
    def children(family, source):
        asm = repair_asm.current(GbaNet(), GBA, STORED, source)
        context = library_registry.draft_context(source, 'f', '', 'arm', asm, ())
        repair = registry.get(family)
        return repair.function()(**repair.arguments(context))

    new = 'void sub_0801FFA4(void);\n\nvoid f(void) {\n    *(s32 *) 0x03000000 = 0;\n    sub_0801FFA4();\n}\n'
    assert children('arm_untouched_param_argument', new)
    old = 'void f(void *arg0) {\n    if (M2C_FIELD(arg0, s32 *, 0) != 0) {\n        sub_08000148();\n    }\n}\n'
    assert children('arm_call_veneer_indirect', old)
    every_call = consoles.get('gba').draft_call_names(STORED, GbaNet().symbols(1).name_at)
    repair = registry.get('arm_call_veneer_indirect')
    assert not repair.function()(**repair.arguments(library_registry.draft_context(old, 'f', '', 'arm', every_call, ())))


def test_the_donor_profile_repairs_read_the_respelled_calls(monkeypatch):
    """One of the lanes that passed the stored assembly straight on."""
    seen = []
    monkeypatch.setattr(draft_repairs, 'variants', lambda source, name, arch, asm, *a, **k: seen.append(asm) or [])
    row = {'name': 'f', 'asm': STORED}
    similar_matches.donor_repairs(GbaNet(), GBA | {'arch': 'arm'}, row, 'void f(void) { sub_0801FFA4(); }', {}, '')
    assert 'bl sub_0801FFA4\n' in seen[0] and row['asm'] == STORED


def test_canonical_assembly_names_every_current_target_without_a_source():
    out = repair_asm.canonical(Net(), {}, ASM)
    assert 'jal        sprintf' in out and 'jal        strcmp' in out and '%lo(sBusy)' in out
    assert 'jal        func_80045398' in out
    assert repair_asm.canonical(object(), {}, ASM) == ASM


def test_data_filed_as_a_neighbour_plus_an_offset_is_named_as_the_source_names_it():
    """The split spelled D_80022D24 as `D_80022B20 + 0x204`, so a rule guarded on `%lo(name)` never fired."""
    asm = 'lui $v0, %hi(D_80022B20 + 0x204)\n lbu $v0, %lo(D_80022B20 + 0x204)($v0)\n lw $a0, %lo(D_8006DF00 + 96)($a0)\n'
    out = repair_asm.current(Net(), {}, asm, 'extern u8 D_80022D24; void f(void) { sBusy = D_80022D24; }')
    assert '%hi(D_80022D24)' in out and '%lo(D_80022D24)($v0)' in out
    assert '%lo(sBusy)($a0)' in out  # a renamed one, by its new name
    assert repair_asm.current(Net(), {}, asm, 'void f(void) {}') == asm
