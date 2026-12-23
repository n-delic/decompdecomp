"""Cutting off a second function that luvdis left as `.byte` rows after the first one's literal pool."""
import struct

from decompnet.consoles.gba.split import split_function

FIRST = struct.pack('<2H', 0xB500, 0xBD00) + struct.pack('<I', 0x08000200)  # push {lr}; pop {pc}; pool
# ldr r0, [r1, #0]; cmp r0, #0; beq +1; subs r0, #1; bx lr; padding
SECOND = struct.pack('<6H', 0x6808, 0x2800, 0xD000, 0x3801, 0x4770, 0x0000)
ROW = {'name': 'sub_08000100', 'vram': 0x08000100, 'target': FIRST + SECOND, 'meta': '{"thumb": true}',
       'asm': '\tthumb_func_start sub_08000100\nsub_08000100:\n\tpush {lr}\n\tpop {pc}\n'
              '_08000104: .4byte 0x08000200\n\t.byte ' + ', '.join(f'0x{b:02X}' for b in SECOND) + '\n'}


def test_the_bytes_after_the_pool_become_a_function_with_instructions():
    head, tail = split_function(ROW, 0x08000108, 'sub_08000108')
    assert head.code == FIRST and tail.code == SECOND
    assert head.asm.rstrip().endswith('_08000104: .4byte 0x08000200') and '.byte' not in head.asm
    assert '.byte' not in tail.asm
    for line in ('ldr r0, [r1]', 'cmp r0, #0', 'beq .Lcut_8', 'subs r0, #1', '.Lcut_8:', 'bx lr'):
        assert line in tail.asm, tail.asm


def test_a_cut_inside_a_byte_row_and_a_tail_that_is_no_function_keep_their_bytes():
    row = dict(ROW, asm=ROW['asm'].replace('_08000104: .4byte 0x08000200\n\t.byte ', '\t.byte 0x00, 0x02, 0x00, 0x08, '))
    head, tail = split_function(row, 0x08000108, 'sub_08000108')
    assert head.asm.rstrip().endswith('.byte 0x00, 0x02, 0x00, 0x08') and 'bx lr' in tail.asm
    data = dict(ROW, target=FIRST + b'\xff' * 12,
                asm=ROW['asm'].rsplit('\t.byte', 1)[0] + '\t.byte ' + ', '.join(['0xFF'] * 12) + '\n')
    _, tail = split_function(data, 0x08000108, 'sub_08000108')
    assert '.byte 0xFF' in tail.asm
