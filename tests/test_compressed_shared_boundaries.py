"""Shared entries are retained when a competing mapping is compressed data."""
import random
import zlib
from dataclasses import replace
from pathlib import Path

import pytest
import rabbitizer

from decompnet import consoles
from decompnet.rom.automatic_boundaries import compressed_shared_leaf, repair
from decompnet.rom.split import AsmLine, DataSymbol, RomFunction, Segment

BASE = 0x80001000


def fixture(float_head=False, call_head=True, executable_alias=False):
    decoded = bytearray(random.Random(1).randbytes(0x300))
    words = ([0x3c017005, 0xc42d4244, 0x460d6300, 0x46006302, 0x46006300, 0x03e00008, 0]
             if float_head else [0x00a03020, 0x00851020, 0x00431020, 0x03e00008, 0])
    head_end = 0x10c if float_head else 0x104
    body_end = 0x11c if float_head else 0x114
    decoded[0x100:body_end] = b''.join(w.to_bytes(4, 'big') for w in words)
    caller = [0x0c000000 | ((BASE+(0x100 if call_head else head_end)) >> 2 & 0x3ffffff), 0,
              0x0c000000 | ((BASE+head_end) >> 2 & 0x3ffffff), 0, 0x03e00008, 0]
    decoded[0x200:0x218] = b''.join(w.to_bytes(4, 'big') for w in caller)
    if executable_alias:
        # In a stored DEFLATE block the source word at offset 0x100 comes
        # from this earlier decoded position and is a real return instruction.
        decoded[0xf6:0xfa] = (0x03e00008).to_bytes(4, 'big')
    encoder = zlib.compressobj(level=0 if executable_alias else -1, wbits=-15)
    packed = encoder.compress(decoded) + encoder.flush()
    image = (b'\x11\x73'+len(decoded).to_bytes(3, 'big')+packed).ljust(0x1000, b'\0')+decoded

    def function(start, end):
        lines = []
        for at in range(start, end, 4):
            word = int.from_bytes(decoded[at:at+4], 'big')
            inst = rabbitizer.Instruction(word, BASE+at)
            text = inst.disassemble().split(None, 1)
            lines.append(AsmLine(0x1000+at, BASE+at, word, inst.getOpcodeName(), text[1] if len(text)>1 else ''))
        return RomFunction(f'func_{BASE+start:08X}', BASE+start, 0x1000+start, 'expanded', lines, Path())

    return bytes(image), [function(0x100, head_end), function(head_end, body_end), function(0x200, 0x218)], [
        Segment('compressed', 0, 0x1000, BASE), Segment('expanded', 0x1000, 0x1300, BASE)]


@pytest.mark.parametrize('case', ['valid', 'interior', 'data', 'wrong_size', 'damaged_stream',
                                  'changed_body', 'foreign_mapping', 'unclosed', 'sdk_tail'])
def test_compressed_mapping_needs_exact_closed_evidence(case, monkeypatch):
    image, functions, segments = fixture()
    head, tail = functions[:2]
    data = [DataSymbol('table', BASE+0x108, 0x1108, 4, 'data')] if case == 'data' else []
    entered = {BASE+0x108} if case == 'interior' else set()
    if case == 'wrong_size':
        image = image[:2] + (0x301).to_bytes(3, 'big') + image[5:]
    if case == 'damaged_stream':
        image = image[:8] + bytes(4) + image[12:]
    if case == 'changed_body':
        image = image[:head.rom] + bytes(4) + image[head.rom+4:]
    if case == 'foreign_mapping':
        segments.append(Segment('foreign', 0x2000, 0x2300, BASE))
    if case == 'unclosed':
        tail = replace(tail, lines=tail.lines[:-2] + [replace(tail.lines[-2], word=0), tail.lines[-1]])
    if case == 'sdk_tail':
        monkeypatch.setattr('decompnet.rom.automatic_boundaries.identified_sdk_tail', lambda *args: True)
    assert compressed_shared_leaf(head, tail, image, consoles.get('n64'), 'big', segments, entered, data) == (case == 'valid')


def test_repair_keeps_both_called_entries_as_aliases():
    image, functions, segments = fixture()
    data = []
    result = repair(functions, data, image, consoles.get('n64'), segments)
    head = next(f for f in result if f.rom == 0x1100)
    assert head.size == 20
    assert head.entry_aliases == {BASE+0x104: functions[1].name}
    assert any(d.vram == BASE+0x104 and d.kind == 'func' for d in data)


def test_float_setup_preserves_called_tail():
    image, functions, segments = fixture(float_head=True)
    data = []
    result = repair(functions, data, image, consoles.get('n64'), segments)
    head = next(f for f in result if f.rom == 0x1100)
    assert head.size == 28
    assert head.entry_aliases == {BASE+0x10c: functions[1].name}


def test_uncalled_prefix_is_not_joined_from_compressed_mapping():
    image, functions, segments = fixture(call_head=False)
    result = repair(functions, [], image, consoles.get('n64'), segments)
    head = next(f for f in result if f.rom == 0x1100)
    assert head.size == 4
    assert not head.entry_aliases


def test_call_from_another_bank_does_not_prove_prefix_entry():
    image, functions, segments = fixture(call_head=False)
    caller = functions[2]
    word = 0x0c000000 | ((BASE+0x100) >> 2 & 0x3ffffff)
    address = BASE+0x4000
    line = replace(caller.lines[0], rom=0x2000, vram=address, word=word)
    delay = replace(caller.lines[1], rom=0x2004, vram=address+4)
    ret = replace(caller.lines[-2], rom=0x2008, vram=address+8)
    slot = replace(caller.lines[-1], rom=0x200c, vram=address+12)
    foreign = replace(caller, name='other_caller', rom=0x2000, vram=address,
                      segment='other', lines=[line, delay, ret, slot])
    image = image.ljust(0x2000, b'\0') + b''.join(x.word.to_bytes(4, 'big') for x in foreign.lines)
    segments.append(Segment('other', 0x2000, 0x2010, address))
    result = repair(functions+[foreign], [], image, consoles.get('n64'), segments)
    assert next(f for f in result if f.rom == 0x1100).size == 4


def test_same_bank_calls_work_when_global_call_evidence_is_suppressed(monkeypatch):
    from decompnet.rom import automatic_boundaries

    image, functions, segments = fixture()
    original = automatic_boundaries._scan_image_and_references
    def without_global_calls(*args, **kwargs):
        pointers, references, _, transfers, bodies = original(*args, **kwargs)
        return pointers, references, set(), transfers, bodies
    monkeypatch.setattr(automatic_boundaries, '_scan_image_and_references', without_global_calls)
    result = repair(functions, [], image, consoles.get('n64'), segments)
    head = next(f for f in result if f.rom == 0x1100)
    assert head.size == 20
    assert head.entry_aliases == {BASE+0x104: functions[1].name}


def test_executable_competing_entry_is_not_reclassified():
    image, functions, segments = fixture(executable_alias=True)
    assert image[0x100:0x104] == (0x03e00008).to_bytes(4, 'big')
    assert not compressed_shared_leaf(*functions[:2], image, consoles.get('n64'), 'big', segments, set(), [])
