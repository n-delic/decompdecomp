"""compiler_passes for IDO: ugen's assembly before as1 schedules it (app/ido_stages.py). IDO near-misses were worked
blind, with no stage to say whether a row was decided by the allocator or by as1's scheduler."""
import pytest

from decompnet import toolchains
from decompnet.app import compiler_passes, ido_stages
from decompnet.network import NetworkError

UGEN = '''\t.verstamp\t7 10
\t.option\tpic0
\t.file\t2 "context.h"
\t.file\t3 "func.c"
\t.ent\tother 2
other:
\tj\t$31
\t.end\tother
\t.globl\tf
\t.loc\t3 1
 #   1\tint f(int *a, int n){
\t.ent\tf 2
f:
\t.option\tO2
\t.frame\t$sp, 0, $31
\t.loc\t3 2
\tmove\t$3, $0
\tble\t$5, 0, $35
\t.loc\t2 7
\tlw\t$7, g
$35:
\t.loc\t3 4
\tmove\t$2, $3
\t.livereg\t0x2000FF0E,0x00000FFF
\tj\t$31
\t.end\tf
'''


def test_the_function_is_cut_out_with_the_c_line_of_each_instruction():
    text = ido_stages.function_assembly(UGEN, 'f')
    assert text.split('\n') == ['      L2  move $3, $0', '      L2  ble $5, 0, $35', '  Lcontext.h:7  lw $7, g',
                                '$35:', '      L4  move $2, $3', '      L4  j $31']
    assert ido_stages.function_assembly(UGEN, 'other') == '          j $31'
    assert ido_stages.function_assembly(UGEN, 'missing') is None


def test_the_tool_accepts_ugen_and_renders_how_to_read_it():
    with pytest.raises(NetworkError, match='ugen'):
        compiler_passes.run(None, None, 's', 'f', 'r', passes=['nope'])
    text = ido_stages.render({'toolchain': 'ido-7.1', 'original_flags': ['-O2'], 'output_unchanged': True,
                              'stages': {'ugen': {'bytes': 12, 'excerpt': '  L2  move $3, $0'}}}, 'r1')
    assert 'revision r1' in text and 'move $3, $0' in text and 'as1' in text and 'Warning' not in text
    assert 'Warning' in ido_stages.render({'output_unchanged': False, 'stages': {}}, 'r1')


def test_only_the_recompiled_ido_is_read(monkeypatch):
    monkeypatch.setattr(toolchains, 'installed', lambda tid: True)
    assert ido_stages.supported('ido-7.1') and ido_stages.supported('ido-5.3')
    assert not ido_stages.supported('ido-5.2')  # IRIX emulation: its driver keeps no stage files
    assert not ido_stages.supported('gcc-2.7.2-kmc') and not ido_stages.supported('')


@pytest.mark.parametrize('compiler', ['ido-7.1', 'ido-5.3'])
def test_a_real_ido_compile_keeps_its_ugen_stage_and_leaves_the_code_alone(tmp_path, compiler):
    # IDO 5.3's -keep keeps no ugen assembly: the listing flag gets it from both
    if not toolchains.installed(compiler):
        pytest.skip(f'{compiler} is not installed')
    profile = {'toolchain': compiler, 'flags': ['-O2', '-mips2', '-G', '0', '-non_shared']}
    source = 'int f(int *a, int n) {\n    int i, s = 0;\n    for (i = 0; i < n; i++)\n        s += a[i] * g;\n    return s;\n}'
    result = ido_stages.diagnose(profile, 'extern int g;\n', source, 'f', root=tmp_path, keep_files=True)
    assert not result.get('skipped'), result
    assert result['output_unchanged']  # and in the tests' deep temp folder, where ugen's listing needs a short TMPDIR
    stage = result['stages']['ugen']['excerpt']
    assert ' g' in stage and 'mul' in stage  # ugen's macros, before as1 expands them
    assert any(line.lstrip().startswith('L4') for line in stage.split('\n'))  # the loop body's own C line
    assert '.ent' in result['files']['s']


def test_compiler_passes_routes_an_ido_function_to_its_stages(monkeypatch):
    class Net:
        def _context(self, project, unit):
            return {'header': ''}

        def cfg(self, proj):
            return {}

    seen = {}
    monkeypatch.setattr(compiler_passes, 'compiler_for', lambda cfg, vram, fn: {'toolchain': 'ido-7.1', 'flags': ['-O2']})
    monkeypatch.setattr(ido_stages, 'supported', lambda tid: tid == 'ido-7.1')
    monkeypatch.setattr(ido_stages, 'diagnose', lambda profile, header, source, name, **kw: seen.update(name=name) or
                        {'toolchain': 'ido-7.1', 'output_unchanged': True, 'stages': {'ugen': {'excerpt': '  L1  jr $31'}}})
    out = compiler_passes.report(Net(), {'id': 1, 'root': '.'}, {'name': 'f', 'unit': 'u', 'vram': 0}, 'int f;')
    assert seen == {'name': 'f'} and 'jr $31' in out and 'ugen' in out


LEAF = """void f(int *p, int n) {
    int i, s, t;
    FIRST
    for (i = 0; i < n; i++) { s += p[i]; t ^= p[i]; }
    p[0] = s; p[1] = t;
}"""


@pytest.mark.parametrize('compiler', ['ido-7.1', 'ido-5.3'])
def test_a_leaf_colours_values_in_the_order_they_are_first_assigned(tmp_path, compiler):
    """The rule RULES states (docs/learnings/finding/ido-uopt-register-priority-and-order.md): swapping two first
    assignments, and nothing else, swaps the two values' registers."""
    if not toolchains.installed(compiler):
        pytest.skip(f'{compiler} is not installed')
    profile = {'toolchain': compiler, 'flags': ['-O2', '-mips2', '-G', '0', '-non_shared']}
    seen = []
    for first in ('s = 0; t = 1;', 't = 1; s = 0;'):
        result = ido_stages.diagnose(profile, '', LEAF.replace('FIRST', first), 'f', root=tmp_path)
        stage = result['stages']['ugen']['excerpt']
        seen.append(('$2, $0' in stage, '$3, 1' in stage, '$2, 1' in stage, '$3, $0' in stage))
    assert seen == [(True, True, False, False), (False, False, True, True)]
    assert 'first appear' in ido_stages.RULES
