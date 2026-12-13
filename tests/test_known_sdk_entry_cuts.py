"""A project imported before the console knew an image's SDK entries kept the merged function: its entry fixes cut
it where a new import would (boundary_repairs._known_entries, Console.sdk_entry_cuts)."""
from decompnet import consoles
from decompnet.app.boundary_repairs import _known_entries
from decompnet.consoles.n64 import sdk_linked


class Cuts:
    def __init__(self, cuts):
        self.cuts = cuts

    def sdk_entry_cuts(self, image):
        return self.cuts


def row(name, vram, rom, size, status='asm', target=b'\x01' * 4):
    return {'name': name, 'vram': vram, 'rom_offset': rom, 'size': size, 'status': status, 'target': target}


def test_a_merged_function_is_cut_at_the_first_known_entry_inside_it():
    found = {}
    live = [row('__osDispatchThread', 0x80080370, 0x5B770, 516), row('next', 0x80080574, 0x5B974, 32)]
    _known_entries(Cuts((0x5B770, 0x5B8EC, 0x5B8F8, 0x5B900, 0x5B974)), b'', live, found)
    fix = found['__osDispatchThread']
    assert (fix.kind, fix.at, fix.confidence) == ('split_end', 0x800804EC, 'auto') and 'next' not in found


def test_matched_code_and_other_fixes_are_left_alone():
    found = {'b': 'earlier'}
    live = [row('a', 0x80000000, 0x1000, 64, status='matched'), row('b', 0x80000040, 0x1040, 64)]
    _known_entries(Cuts((0x1010, 0x1050)), b'', live, found)
    assert found == {'b': 'earlier'}


def test_alignment_zeros_between_two_known_entries_are_padding():
    found = {}
    live = [row('zeros', 0x800804F8, 0x5B8F8, 8, status='open', target=bytes(8)),
            row('words', 0x80000000, 0x5B8F8, 8, status='open', target=b'\0\0\0\1' * 2)]
    _known_entries(Cuts((0x5B8EC, 0x5B8F8, 0x5B900)), b'', live[:1], found)
    assert found['zeros'].kind == 'padding'
    found = {}
    _known_entries(Cuts((0x5B8EC, 0x5B8F8, 0x5B900)), b'', live[1:], found)
    assert found == {}


def test_only_an_image_with_the_reviewed_bytes_has_cuts():
    assert consoles.get('n64').sdk_entry_cuts(b'\0' * 0x60000) == ()
    assert consoles.get('ps1').sdk_entry_cuts(b'') == ()
    assert sdk_linked.entry_cuts(b'') == ()
