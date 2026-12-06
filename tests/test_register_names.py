"""Register-only differences are recognised on every processor, not just where registers are written `$s0`
(a GBA game's near misses that only swapped r4 and r5 never reached the register-allocation search)."""
import pytest

from decompnet.app import allocation_evidence, allocation_search, repair_ranking, search_frontier

SWAPS = {
    'mips': ('$s0', '$s1'),
    'arm': ('r4', 'r5'),
    'thumb': ('r8', 'sl'),
    'ppc': ('r30', 'r31'),
    'ppc64': ('f1', 'f2'),
    'x86': ('esi', 'edi'),
    'x86_64': ('r12d', 'r13d'),
}


def swapped(a, b):
    """Two registers trading places, as the judge marks the rows."""
    return [('r', f'mov {a}, {b}', f'mov {b}, {a}'),
            (' ', 'nop', 'nop'),
            ('r', f'add {b}, {a}', f'add {a}, {b}')]


@pytest.mark.parametrize('arch', sorted(SWAPS))
def test_a_register_swap_is_register_only_on_every_processor(arch):
    a, b = SWAPS[arch]
    rows = swapped(a, b)
    found = allocation_evidence.diagnose(rows, arch)
    assert found['register_only']
    assert sorted(found['register_map']) == sorted([(a, b), (b, a)])
    assert found['register_cycles'] == [sorted([a, b])]
    assert allocation_search.near_registers(rows, arch)
    assert allocation_search.allowance(found) == allocation_search.LIMIT


def test_thumb_operand_forms():
    rows = [('r', 'ldr r1, [pc, #0x10]', 'ldr r0, [pc, #0x10]'),
            ('r', 'str r1, [r4, #0x20]', 'str r0, [r4, #0x20]')]
    found = allocation_evidence.diagnose(rows, 'arm')
    assert found['register_only'] and found['register_map'] == [('r1', 'r0')]


@pytest.mark.parametrize('left, right', [
    ('movs r0, #1', 'movs r0, #2'),            # another constant, even if the judge marked it a register row
    ('ldr r0, [r1, #4]', 'ldr r0, [r1, #8]'),  # another offset
    ('bl sub_08000100', 'bl sub_08000200'),    # another callee
])
def test_other_differences_are_not_register_only(left, right):
    assert not allocation_evidence.diagnose([('r', left, right)], 'arm')['register_only']


def test_an_unknown_processor_has_no_registers():
    assert not allocation_evidence.diagnose(swapped('r4', 'r5'), 'sh4')['register_only']


def test_search_order_and_frontier_axes_read_arm_registers():
    rows = swapped('r4', 'r5')
    assert search_frontier.shape_axes(rows, 'arm') is not None
    families = ['stack_padding', 'scratch_role_reuse']
    assert repair_ranking.order(families, rows, arch='arm')[0] == 'scratch_role_reuse'
