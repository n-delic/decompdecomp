"""libultra's own compiler profiles for the library functions of an IDO N64 game (consoles/n64/profile_probes.py,
app/profile_drafts.py): about 28 controller pak, EEPROM and motor routines of one game were exact from the reference C
and only needed a per-function profile."""
import io
from types import SimpleNamespace

import pytest
from elftools.elf.elffile import ELFFile

from decompnet import consoles, toolchains
from decompnet.app import profile_drafts, profile_probe
from decompnet.arch.mips_profile_evidence import words_of
from decompnet.compiler import compile_source
from decompnet.consoles.n64 import profile_probes
from decompnet.project import compiler_config

N64 = consoles.get('n64')
GAME = {'toolchain': 'ido-7.1', 'flags': ['-O2', '-mips2', '-G', '0', '-non_shared']}
BEQL = 0x50800001
STACK_READS = [0x8FAE001C, 0x8FAF0018]  # lw $t6, 28($sp); lw $t7, 24($sp)


def names(profiles):
    return [(p['toolchain'], p['flags'][0], p['flags'][1]) for p in profiles]


def test_a_target_with_no_branch_likely_is_tried_as_mips1_first():
    assert names(profile_probes.library('ido-7.1', [0x03E00008, 0])) == [
        ('ido-5.3', '-O2', '-mips1'), ('ido-7.1', '-O2', '-mips1'), ('ido-5.3', '-O1', '-mips2')]


def test_locals_on_the_stack_put_o1_first_and_a_branch_likely_leaves_mips1_out():
    assert names(profile_probes.library('ido-7.1', STACK_READS))[0] == ('ido-5.3', '-O1', '-mips2')
    assert names(profile_probes.library('ido-7.1', [BEQL])) == [('ido-5.3', '-O1', '-mips2')]


def test_a_gcc_game_keeps_its_own_library_probe():
    assert profile_probes.library('gcc-2.7.2-kmc', [0]) == [] == profile_probes.library('sn-n64-281', [0])
    assert consoles.get('ps1').library_profiles('ido-7.1', [0]) == []


@pytest.mark.parametrize('name,expected', [('osPfsFreeBlocks', 3), ('__osContRamRead', 3), ('func_80001000', 0)])
def test_the_draft_pass_plans_them_for_library_functions_only(monkeypatch, name, expected):
    monkeypatch.setattr(profile_drafts, '_ready', lambda toolchain: True)
    net = SimpleNamespace(console=lambda proj: N64, sdk_functions=lambda proj: {})
    monkeypatch.setattr('decompnet.app.sdk_assembly.detected', lambda net, proj: {})
    proj = {'id': 1, 'slug': 'p', 'big_endian': 1}
    fn = {'id': 1, 'name': name, 'target': bytes(8), 'meta': None}
    found = profile_drafts.library_profiles(net, proj, fn, GAME)
    assert len(found) == expected
    plan = profile_drafts.plan('mips', GAME, [{'toolchain': 'ido-7.1', 'flags': ['-O3'], 'matched': 9}], bytes(8),
                               library=found)
    assert [p['flags'] for p in plan] == [*(p['flags'] for p in found), ['-O3']]


def test_a_function_library_detection_finds_counts_whatever_its_name(monkeypatch):
    monkeypatch.setattr('decompnet.app.sdk_assembly.detected', lambda net, proj: {4: {}})
    assert profile_probe.library_function(None, {}, {'id': 4, 'name': 'func_80001000', 'meta': None})
    assert profile_probe.library_function(None, {}, {'id': 5, 'name': 'func_80002000',
                                                     'meta': '{"sdk_display": {"name": "osMotorStart"}}'})
    assert not profile_probe.library_function(None, {}, {'id': 5, 'name': 'func_80002000', 'meta': None})


# --- with the real compiler --------------------------------------------------------------------------------------------

# a homemade routine whose loads the three builds schedule differently
SOURCE = '''
typedef struct { int status; int count; int list[4]; } Queue;
int f(Queue *q, int *out) {
    int i;
    int n = q->count;
    if (q->status == 0) return -1;
    for (i = 0; i < n; i++) {
        out[i] = q->list[i] + q->status;
    }
    return n;
}
'''


def text(tmp_path, profile):
    built = compile_source(compiler_config(tmp_path, {'compiler': dict(profile)}), '', SOURCE, trusted=True)
    assert built.ok, built.stderr
    return ELFFile(io.BytesIO(built.obj)).get_section_by_name('.text').data()


@pytest.mark.parametrize('built_with', [0, 2])
def test_the_planned_profiles_reproduce_a_library_build_that_the_games_own_cannot(tmp_path, built_with):
    for tool in ('ido-5.3', 'ido-7.1'):
        try:
            if not (toolchains.installed(tool) and toolchains.get(tool).supported) or toolchains.runtime_error(tool):
                pytest.skip(f'needs {tool}')
        except toolchains.ToolchainError:
            pytest.skip(f'needs {tool}')
    library = profile_probes.library('ido-7.1', [0])
    target = text(tmp_path, library[built_with])
    assert text(tmp_path, GAME) != target
    planned = profile_probes.library('ido-7.1', words_of(target))
    assert any(text(tmp_path, p) == target for p in planned)
