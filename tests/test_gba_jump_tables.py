"""A Thumb switch's arms, which luvdis leaves as `.byte` rows, are written out for drafts and briefs."""
import struct

import pytest

from decompnet import seeds, toolchains
from decompnet.consoles.gba.jump_tables import switch_listing

# two arms after a two-entry table: a literal pool of their own, and a branch into the middle of the code after them
ROWS = (struct.pack('<2I', 0x0800011C, 0x08000124)
        + struct.pack('<2H', 0x4A00, 0xE004) + struct.pack('<I', 0x12345)  # ldr r2, =0x12345; b _0800012A
        + struct.pack('<2H', 0x2207, 0xE7FF))  # movs r2, #7; b _08000128
LISTING = """\tthumb_func_start sub_08000100
sub_08000100:
\tpush {lr}
\tcmp r0, #0x01
\tbhi _08000128
\tlsls r0, r0, #0x02
\tldr r1, _08000110 @ =0x08000114
\tadds r0, r0, r1
\tldr r0, [r0, #0x00]
\tmov pc, r0
_08000110: .4byte 0x08000114
%s
_08000128:
\tmovs r2, #0x00
\tadds r0, r2, #0x0
\tpop {pc}
""" % '\n'.join('\t.byte ' + ', '.join(f'0x{b:02X}' for b in ROWS[i:i + 8]) for i in range(0, len(ROWS), 8))


def _nothing(address):
    return None, 0


def test_the_table_and_arms_are_written_out():
    out = switch_listing(LISTING, _nothing)
    assert '.byte' not in out
    assert '_08000110: .4byte _08000114\n_08000114:\n.4byte _0800011C\n.4byte _08000124\n' in out
    assert '_0800011C:\n\tldr r2, _08000120 @ =0x00012345\n\tb _0800012A\n_08000120: .4byte 0x00012345' in out
    assert '_08000124:\n\tmovs r2, #7\n\tb _08000128\n' in out
    assert '\tmovs r2, #0x00\n_0800012A:\n\tadds r0, r2, #0x0' in out  # the label the arm's branch needed


@pytest.mark.parametrize('broken', [
    LISTING.replace('mov pc, r0', 'bx r0'),  # no switch
    LISTING.replace('_08000110: .4byte 0x08000114', '_08000110: .4byte 0x08000300'),  # rows aren't the table
    LISTING.replace('_08000128:', '_08000130:'),  # the rows don't end where the next label says
])
def test_anything_else_is_left_as_it_was(broken):
    assert switch_listing(broken, _nothing) == broken


@pytest.mark.skipif(toolchains.installed('m2c') is None, reason='needs m2c')
def test_m2c_drafts_a_switch_from_it():
    draft = seeds.generate_from_asm(switch_listing(LISTING, _nothing), 'sub_08000100', 'old_agbcc', valid=True)
    assert draft and 'switch (' in draft and 'case 1:' in draft, draft
