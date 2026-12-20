import struct

import pytest

from decompnet.consoles.n64.rsp_prefix import trim

from .test_n64code import _function


def test_graphics_boot_variant_needs_vector_and_internal_branch_evidence():
    from decompnet.consoles.n64.port import RSPBOOT
    from decompnet.consoles.n64.rsp_prefix import graphics_spans

    image = bytearray(0xd0 + 0x1000)
    image[:36] = bytes.fromhex('342100010900041a') + RSPBOOT[4:]
    assert list(graphics_spans(image)) == []
    for i in range(64):
        struct.pack_into('>I', image, 0x100 + i * 4, 0x4a000000)
    for i in range(3):
        struct.pack_into('>I', image, 0x200 + i * 4, 0x09000400 + i)
    assert list(graphics_spans(image)) == [(0, len(image))]


def test_trim_inferred_rsp_prefix_preserves_called_cpu_leaf():
    base = 0x80001000
    vectors = [0x4a000037]*64
    leaf = [0x00801021, 0x03e00008, 0]
    frame = base+4*(len(vectors)+len(leaf))
    start = base+4*len(vectors)
    words = vectors+leaf+_function(frame, start)+_function(frame+32, frame)
    image = struct.pack(f'>{len(words)}I', *words)
    ranges = [(0, len(image), base)]
    assert trim(image, ranges, []) == [(256, len(image), start)]
    blocked = words+_function(frame+64, base+4)
    image = struct.pack(f'>{len(blocked)}I', *blocked)
    ranges = [(0, len(image), base)]
    assert trim(image, ranges, []) == ranges


@pytest.mark.parametrize('entry', ['pointers', 'status'])
def test_audio_text_after_bootstrap_requires_vector_program(entry):
    import struct

    from decompnet.consoles.n64.port import RSPBOOT
    from decompnet.consoles.n64.rsp_prefix import audio_spans

    image = bytearray(0xd0 + 0x1000)
    image[:len(RSPBOOT)] = RSPBOOT
    image[0xd0:0xe0] = bytes.fromhex('2018036020170f908c3c00308c3b0034' if entry == 'pointers'
                                      else '400558008c3c00308c3b003430a40001')
    for i in range(64):
        struct.pack_into('>I', image, 0x100 + 4 * i, 0x4a000000)
    for i in range(3):
        struct.pack_into('>I', image, 0x200 + 4 * i, 0x09000400 + i)
    assert list(audio_spans(image)) == [(0, 0x10d0)]
    image[0x100:0x200] = bytes(0x100)
    assert not list(audio_spans(image))

@pytest.mark.parametrize('boot', ['standard', 'variant'])
def test_audio_text_before_bootstrap_accepts_pointer_first_entry(boot):
    from decompnet.consoles.n64.port import RSPBOOT
    from decompnet.consoles.n64.rsp_prefix import audio_spans

    image = bytearray(0x1000 + 0xd0)
    image[:16] = bytes.fromhex('2018036020170f908c3c00308c3b0034')
    for i in range(64):
        struct.pack_into('>I', image, 0x100 + i * 4, 0x4a000000)
    for i in range(3):
        struct.pack_into('>I', image, 0x200 + i * 4, 0x09000400 + i)
    signature = RSPBOOT if boot == 'standard' else bytes.fromhex('342100010900041a') + RSPBOOT[4:]
    image[0x1000:0x1000+len(signature)] = signature
    assert list(audio_spans(image)) == [(0, 0x1000)]
    image[0x100:0x200] = bytes(0x100)
    assert not list(audio_spans(image))


def test_standalone_audio_program_needs_entry_vectors_and_imem_jumps():
    from decompnet.consoles.n64.rsp_prefix import audio_spans

    image = bytearray(0x1100)
    image[0x100:0x10c] = bytes.fromhex('400558008c3c00308c3b0034')
    for i in range(64):
        struct.pack_into('>I', image, 0x200 + i*4, 0x4a000000)
    for i in range(3):
        struct.pack_into('>I', image, 0x300 + i*4, 0x09000400+i)
    assert list(audio_spans(image)) == [(0x100, 0x1100)]
    image[0x300:0x30c] = bytes(12)
    assert not list(audio_spans(image))


def test_vector_graphics_overlays_stop_before_cpu_routine():
    from decompnet.consoles.n64.rsp_prefix import graphics_spans

    entry = bytes.fromhex('4a00002cc81f201bc81e201c')
    overlay = bytes.fromhex('080007f6201f108c200c4000400b5800')
    image = bytearray(0x2800)
    for start in (0x100, 0x14a0):
        image[start:start+12] = entry
        for i in range(64):
            struct.pack_into('>I', image, start+0x100+i*4, 0x4a000037)
        for i in range(3):
            struct.pack_into('>I', image, start+0x300+i*4, 0x0c000400+i)
        image[start+0x1000:start+0x1010] = overlay
    for i in range(64):
        struct.pack_into('>I', image, 0x1100+0x40+i*4, 0x4a000037)
    cpu = bytes.fromhex('3c0a8001254a11608d4b0000316bff0040086000')
    image[0x2640:0x2640+len(cpu)] = cpu
    image[0x2660:0x2664] = bytes.fromhex('03e00008')
    assert list(graphics_spans(image)) == [(0x100, 0x14a0), (0x14a0, 0x2640)]
    image[0x2640:0x2644] = bytes(4)
    assert list(graphics_spans(image)) == [(0x100, 0x14a0)]


def test_vector_overlay_before_called_cpu_frame():
    from decompnet.consoles.n64.rsp_prefix import graphics_spans

    image = bytearray(0x1600)
    start = 0x100
    image[start:start + 12] = bytes.fromhex('4a00002cc81f201bc81e201c')
    for i in range(64):
        struct.pack_into('>I', image, start + 0x100 + i * 4, 0x4a000037)
    for i in range(3):
        struct.pack_into('>I', image, start + 0x300 + i * 4, 0x0c000400 + i)
    image[0x1100:0x1110] = bytes.fromhex('080007f6201f108c200c4000400b5800')
    image[0x1290:0x12a8] = bytes.fromhex('080004848c1800cc000000000000000027bdffc0afbf003c')
    image[0x12c0:0x12c8] = bytes.fromhex('03e0000827bd0040')
    assert list(graphics_spans(image)) == [(start, 0x12a0)]
    image[0x12a4:0x12a8] = bytes(4)
    assert not list(graphics_spans(image))


def test_standard_boot_and_jump_to_vector_graphics():
    from decompnet.consoles.n64.port import RSPBOOT
    from decompnet.consoles.n64.rsp_prefix import graphics_spans

    image = bytearray(0xd0 + 0x1000)
    image[:len(RSPBOOT)] = RSPBOOT
    struct.pack_into('>I', image, 0xd0, 0x090005e8)
    for i in range(64):
        struct.pack_into('>I', image, 0x100 + 4*i, 0x4a000000)
    for i in range(3):
        struct.pack_into('>I', image, 0x200 + 4*i, 0x09000400 + i)
    assert list(graphics_spans(image)) == [(0, len(image))]
    image[0x100:0x200] = bytes(0x100)
    assert not list(graphics_spans(image))


def test_bootstrapped_vector_overlay_stops_before_a_cpu_frame():
    from decompnet.consoles.n64.port import RSPBOOT
    from decompnet.consoles.n64.rsp_prefix import graphics_spans

    image = bytearray(0x1600)
    image[:len(RSPBOOT)] = RSPBOOT
    code = 0xd0
    image[code:code+12] = bytes.fromhex('4a00002cc81f201bc81e201c')
    for i in range(64):
        struct.pack_into('>I', image, code+0x100+i*4, 0x4a000037)
        struct.pack_into('>I', image, code+0x1100+i*4, 0x4a000037)
    for i in range(3):
        struct.pack_into('>I', image, code+0x300+i*4, 0x0c000400+i)
    struct.pack_into('>I', image, code+0xffc, 0x080007f6)
    stop = code+0x1420
    struct.pack_into('>2I', image, stop-24, 0x08000513, 0x4a952748)
    struct.pack_into('>5I', image, stop, 0x27bdffe8, 0xafbf0010, 0x8fbf0010, 0x03e00008, 0x27bd0018)
    assert (0, stop) in list(graphics_spans(image))
    image[stop-20:stop-16] = bytes(4)  # no vector delay-slot evidence
    assert (0, stop) not in list(graphics_spans(image))


def test_graphics_boot_marker_after_return_is_not_cpu_code():
    from decompnet.consoles.n64.port import RSPBOOT
    from decompnet.consoles.n64.rsp_prefix import graphics_spans

    image = bytearray(0x20 + 0xd0 + 0x1000)
    image[0x14:0x20] = bytes.fromhex('03e00008000000006e736967')
    image[0x20:0x44] = bytes.fromhex('342100010900041a') + RSPBOOT[4:]
    for i in range(64):
        struct.pack_into('>I', image, 0x120 + 4*i, 0x4a000000)
    for i in range(3):
        struct.pack_into('>I', image, 0x220 + 4*i, 0x09000400+i)
    assert list(graphics_spans(image)) == [(0x1c, len(image))]
    image[0x14:0x18] = bytes(4)
    assert list(graphics_spans(image)) == [(0x20, len(image))]
    image[0x120:0x220] = bytes(0x100)
    assert not list(graphics_spans(image))


def test_standard_boot_and_vector_setup_needs_rsp_body_evidence(tmp_path):
    import yaml

    from decompnet.consoles.n64.inline_data import apply
    from decompnet.consoles.n64.port import RSPBOOT
    from decompnet.consoles.n64.rsp_prefix import graphics_spans
    from decompnet.rom.split import code_ranges

    image = bytearray(0xd0 + 0x1000)
    image[:len(RSPBOOT)] = RSPBOOT
    image[0xd0:0xdc] = bytes.fromhex('4a00002cc81f201bc81e201c')
    for i in range(64):
        struct.pack_into('>I', image, 0x100 + 4*i, 0x4a000000)
    for i in range(3):
        struct.pack_into('>I', image, 0x300 + 4*i, 0x0c000400 + i)
    assert list(graphics_spans(image)) == [(0, len(image))]
    padded = bytes(0x100) + image + bytes(0x100)
    config = tmp_path / 'game.yaml'
    config.write_text(yaml.safe_dump({'segments': [
        {'type': 'code', 'start': 0, 'vram': 0x80000000, 'subsegments': [[0, 'c', 'text']]}, [len(padded)]]}))
    apply(config, padded, lambda *_: None)
    assert code_ranges(config) == [(0, 0x100, 0x80000000),
                                   (0x11d0, len(padded), 0x800011d0)]
    image[0x300:0x30c] = bytes(12)
    assert not list(graphics_spans(image))


def test_graphics_overlay_block_requires_known_boot_and_vector_evidence():
    from decompnet.consoles.n64.port import RSPBOOT
    from decompnet.consoles.n64.rsp_prefix import graphics_overlay_blocks

    image = bytearray(0xd0+0x2000)
    image[:len(RSPBOOT)] = RSPBOOT
    code, overlay = 0xd0, 0x10d0
    image[code:code+12] = bytes.fromhex('4a00002cc81f201bc81e201c')
    image[overlay:overlay+16] = bytes.fromhex('201f1088200c4000408c20000000000d')
    for base in (code, overlay):
        for i in range(64):
            struct.pack_into('>I', image, base+0x100+i*4, 0x4a000037)
        for i in range(3):
            struct.pack_into('>I', image, base+0x300+i*4, 0x08000400+i)
    struct.pack_into('>I', image, overlay-4, 0x080007f6)
    assert list(graphics_overlay_blocks(image)) == [(0, len(image), overlay, len(image))]
    image[overlay+0x100:overlay+0x200] = bytes(0x100)
    assert not list(graphics_overlay_blocks(image))


def test_graphics_overlay_extends_sources_only_after_bounded_vector_tail():
    from decompnet.consoles.n64.port import RSPBOOT
    from decompnet.consoles.n64.rsp_prefix import graphics_overlay_blocks

    end = 0x10d0
    source_end = end+0x1240
    image = bytearray(source_end+0x200)
    image[:len(RSPBOOT)] = RSPBOOT
    image[0xd0:0xdc] = bytes.fromhex('4a00002cc81f201bc81e201c')
    image[end:end+16] = bytes.fromhex('201f1088200c4000408c20000000000d')
    for base in (0xd0, end, end+0x1000):
        for i in range(64): struct.pack_into('>I', image, base+0x100+i*4, 0x4a000037)
    for base in (0xd0, end):
        for i in range(3): struct.pack_into('>I', image, base+0x300+i*4, 0x08000400+i)
    struct.pack_into('>I', image, end-4, 0x080007f6)
    struct.pack_into('>4I', image, source_end-12, 0x09000446, 0, 0, 0x27bdffe8)
    struct.pack_into('>4I', image, source_end+4, 0xafbf0010, 0x8fbf0010, 0x03e00008, 0x27bd0018)
    assert list(graphics_overlay_blocks(image)) == [(0, source_end, end, end+0x1000)]
    image[source_end-8:source_end-4] = b'\0\0\0\1'
    assert list(graphics_overlay_blocks(image)) == [(0, end+0x1000, end, end+0x1000)]


def test_unbootstrapped_graphics_overlays_stop_before_cpu_frame():
    from decompnet.consoles.n64.rsp_prefix import graphics_spans

    start, overlay, tail, stop = 0x20, 0x1020, 0x2020, 0x2440
    image = bytearray(stop+0x200)
    image[start:start+12] = bytes.fromhex('4a00002cc81f201bc81e201c')
    image[overlay:overlay+16] = bytes.fromhex('201f1088200c4000408c20000000000d')
    for base in (start, overlay):
        for i in range(64):
            struct.pack_into('>I', image, base+0x100+i*4, 0x4a000037)
    struct.pack_into('>I', image, overlay-4, 0x080007f6)
    for i in range(4):
        struct.pack_into('>I', image, tail+0x100+i*4, 0x4a000037)
        struct.pack_into('>I', image, tail+0x140+i*4, 0x08000400+i)
    struct.pack_into('>5I', image, stop-16, 0x08000484, 0x8c1800cc, 0, 0, 0x27bdffe0)
    struct.pack_into('>4I', image, stop+4, 0xafbf0018, 0x8fbf0018, 0x03e00008, 0x27bd0020)
    assert (start, stop) in list(graphics_spans(image))
    image[overlay+0x100:overlay+0x200] = bytes(0x100)
    assert (start, stop) not in list(graphics_spans(image))


def test_linked_microcode_runs_from_the_bootstrap_to_the_next_cpu_code():
    """A packed shooter's F3DEX, L3DEX and audio text followed its bootstrap as one run, all of it unknown."""
    from decompnet.consoles.n64.port import RSPBOOT
    from decompnet.consoles.n64.rsp_prefix import linked_regions

    image = bytearray(0x2000)
    image[0x100:0x100+len(RSPBOOT)] = RSPBOOT
    for i in range(80):  # two programs' vector code, scalar RSP code between them
        struct.pack_into('>I', image, 0x200 + i * 4, 0x4a000000)
        struct.pack_into('>I', image, 0xa00 + i * 4, 0xc8000000)  # lwc2
    struct.pack_into('>I', image, 0xb48, 0x09000446)  # its last jump into IMEM; the delay slot follows
    struct.pack_into('>I', image, 0xc00, 0x27bdffe8)  # a CPU stack frame: the CPU's code
    assert list(linked_regions(bytes(image))) == [dict(
        offset=0x100, size=0xa50, kind='microcode', label='RSP microcode', confidence='validated',
        reason=next(linked_regions(bytes(image)))['reason'])]
    # A function or segment the import knows ends the run first.
    assert next(linked_regions(bytes(image), [dict(rom_offset=0x800)]))['size'] == 0x350-0x100  # its last vector word, delay slot, alignment
    # Without a microcode's vector code a bootstrap match is not enough.
    image[0x200:0xc00] = bytes(0xa00)
    assert list(linked_regions(bytes(image))) == []
