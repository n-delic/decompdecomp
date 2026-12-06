from types import SimpleNamespace

import pytest

from decompnet.app import switch_tables


@pytest.mark.parametrize('byteorder', ['big', 'little'])
def test_table_scan_needs_no_rom_reader_for_a_return_only_function(byteorder):
    def open_rom(*args):
        pytest.fail('A return through ra cannot dispatch a jump table')

    net = SimpleNamespace(is_rom=lambda _: True, reader=open_rom)
    target = bytes(24) + (0x03E00008).to_bytes(4, byteorder) + bytes(4)
    proj = {'arch': 'mips', 'big_endian': byteorder == 'big'}
    fn = {'target': target, 'vram': 0x80001000, 'asm': ''}
    assert switch_tables.read(net, proj, fn) == []


def test_asm_table_in_an_address_several_overlay_banks_cover_is_no_table():
    """A raw-slot overlay function whose assembly mentions data that other banks cover at the same address: the reader
    refuses to guess, and the function's tools (fast_judge --header, prove_chain) still start with no table."""
    from decompnet.network import NetworkError

    def ambiguous(*_):
        def read(address, count):
            raise NetworkError('Cannot verify bytes: multiple ROM overlays cover this address')
        return read

    symbols = SimpleNamespace(resolve=lambda name: 0x80123BDA)
    net = SimpleNamespace(is_rom=lambda _: True, reader=ambiguous, symbols=lambda _: symbols,
                          cfg=lambda _: {'segments': [{'vram': 0x80100000, 'rom_start': 0x1000},
                                                      {'vram': 0x80100000, 'rom_start': 0x9000}]})
    asm = ('addiu $v0, $a0, -1\nsltiu $v1, $v0, 5\nbeqz $v1, .L1\nlui $at, %hi(D_80123BDA)\n')
    proj = {'id': 1, 'arch': 'mips', 'big_endian': True}
    fn = {'target': bytes(32), 'vram': 0x80122A68, 'size': 32, 'asm': asm}
    assert switch_tables._read(net, proj, fn) == []
