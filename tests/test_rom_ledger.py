"""The ROM Explorer's ledger: header bytes, whole-range padding, conflicting claims and totals by type.

Ideas from the N64-Decomp-Kit's byte ledger (GPL-3.0): every byte has a class, fill is padding, and two claims on one
range are reported rather than one silently winning.
"""
from decompnet import consoles
from decompnet.rom import explorer

HEADER = ((0, 0x40, 'Cartridge header'), (0x40, 0x1000, 'IPL3 boot code'))


def _image():
    image = bytearray(0x3000)
    image[:0x1000] = bytes(range(256)) * 16          # header and boot: not fill, so unknown without the console's layout
    image[0x1000:0x1800] = b'\x37' * 0x800           # one repeated byte that isn't fill
    image[0x1800:0x2000] = b'\xff' * 0x800           # fill
    image[0x2000:0x3000] = bytes(range(256)) * 16    # code
    return bytes(image)


def _row(report, offset):
    return next(r for r in report['regions'] if r['start'] <= offset < r['end'])


def test_header_padding_and_totals_by_type():
    fn = dict(name='func_80000400', rom_offset=0x2000, size=0x1000, vram=0x80000400, relocs=[])
    report = explorer.analyse(_image(), [], [fn], [], header=HEADER)
    assert _row(report, 0x10)['kind'] == 'rom header' and _row(report, 0x800)['kind'] == 'rom header'
    assert _row(report, 0x800)['evidence'][0]['label'] == 'IPL3 boot code'
    assert _row(report, 0x1800)['kind'] == 'padding' and _row(report, 0x1800)['confidence'] == 'validated'
    assert _row(report, 0x1000)['kind'] == 'repeated bytes'   # not 0x00/0xFF: stays a tentative clue
    assert report['kinds'] == {'rom header': 0x1000, 'repeated bytes': 0x800, 'padding': 0x800, 'code': 0x1000}
    assert report['conflicts'] == []
    # Without the layout (a fork's game file) the same bytes stay unknown.
    assert _row(explorer.analyse(_image(), [], [fn], []), 0x10)['kind'] == 'unknown'


def test_padding_needs_the_whole_range_not_only_its_sample():
    image = bytearray(0x3000)
    image[0x2f00:0x2f80] = b'\x01' * 0x80   # past the 4 KiB sample of a range of fill around it
    report = explorer.analyse(bytes(image), [], [], [])
    assert _row(report, 0)['kind'] == 'padding' and _row(report, 0)['end'] == 0x2f00
    assert _row(report, 0x2f00)['kind'] != 'padding'
    # A short run of fill inside something unexplained is not cut out: it can be part of the data.
    image = bytearray(range(256)) * 48
    image[0x100:0x140] = bytes(0x40)
    assert all(r['kind'] != 'padding' for r in explorer.analyse(bytes(image), [], [], [])['regions'])


def test_a_function_over_a_validated_asset_is_a_conflict():
    fn = dict(name='func_80000400', rom_offset=0x2000, size=0x1000, vram=0x80000400, relocs=[])
    asset = dict(offset=0x2800, size=0x400, kind='image', label='Texture', confidence='validated')
    report = explorer.analyse(_image(), [], [fn], [], assets=[asset])
    assert report['conflicts'] == [dict(start=0x2800, end=0x2c00, size=0x400, functions=['func_80000400'], asset='Texture')]
    assert _row(report, 0x2800)['kind'] == 'code'
    assert any(e['label'] == 'Conflicting claims' for e in _row(report, 0x2800)['evidence'])


def test_n64_names_its_header_and_other_consoles_none():
    assert consoles.get('n64').rom_header == HEADER
    assert consoles.get('ps1').rom_header == ()
