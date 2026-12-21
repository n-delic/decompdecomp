"""Room checkouts can shorten overlay suffixes without changing the address they spell."""
import json
import pickle
import struct
from types import SimpleNamespace

import pytest

from decompnet.rom import match, split
from decompnet.rom.symbols import Symbol, SymbolTable, address_name, layout_scopes

# Two overlays at one address (the second reaches further, and has .bss), and one elsewhere.
SPLIT = {'segments': [
    {'name': 'code_80140000_1000', 'type': 'code', 'start': 0x1000, 'vram': 0x80140000, 'exclusive_ram_id': 'slot'},
    {'name': 'raw_slot_03', 'type': 'code', 'start': 0x2000, 'vram': 0x80140000, 'bss_size': 0x800, 'exclusive_ram_id': 'slot'},
    {'name': 'code_80120000', 'type': 'code', 'start': 0x5000, 'vram': 0x80120000},
    [0x6000, 'bin', 'assets'], [0x7000]]}
SCOPES = split.segment_scopes(SPLIT)


@pytest.mark.parametrize('prefix',['D','func','jtbl','RO','bss'])
@pytest.mark.parametrize('suffix',['overlay_001','ovl_01','ovl_001'])
def test_overlay_automatic_names_resolve_to_their_encoded_address(prefix,suffix):
    assert SymbolTable().resolve(f'{prefix}_80123456_{suffix}')==0x80123456


def test_explicit_names_take_precedence_and_malformed_suffixes_are_not_guessed():
    symbols=SymbolTable([Symbol('D_80123456_ovl_01',0x80123460)])
    assert symbols.resolve('D_80123456_ovl_01')==0x80123460
    for suffix in ('ovl_room','ovl_00001','overlay_01','ovl_01_other'):
        assert symbols.resolve('D_80123456_'+suffix) is None


@pytest.mark.parametrize('prefix', ['D', 'jtbl', 'RO', 'STR', 'FLT', 'DBL', 'B', 'func'])
def test_a_segments_suffix_resolves_inside_that_segment(prefix):
    """The assembly and m2c's drafts call an overlay's data D_80140820_raw_slot_03; the judge called it unknown."""
    table = SymbolTable(scopes=SCOPES)
    assert table.resolve(f'{prefix}_80140820_code_80140000_1000') == 0x80140820
    assert table.resolve(f'{prefix}_80142FFC_raw_slot_03') == 0x80142FFC
    assert table.resolve(f'{prefix}_801437FF_raw_slot_03') == 0x801437FF  # its .bss


@pytest.mark.parametrize('name', [
    'D_80140820_foo', 'D_80140820_code_80140000', 'D_80140820_code_80140000_2000',  # no such segment
    'D_80142000_code_80140000_1000',  # past this overlay: the address is only the other one's
    'D_80143800_raw_slot_03', 'D_8013FFFC_raw_slot_03',  # past the .bss, and before the code
    'D_80120000_raw_slot_03', 'D_80140820x_raw_slot_03', 'thing_80140820_raw_slot_03'])
def test_a_made_up_suffix_or_another_overlays_address_stays_unknown(name):
    assert SymbolTable(scopes=SCOPES).resolve(name) is None


def test_a_name_in_the_table_wins_and_copies_keep_the_segments():
    table = SymbolTable([Symbol('D_80140820_raw_slot_03', 0x80141000)], lambda: SCOPES)
    for each in (table, table.copy(), pickle.loads(pickle.dumps(table))):
        assert each.resolve('D_80140820_raw_slot_03') == 0x80141000
        assert each.resolve('D_80140824_raw_slot_03') == 0x80140824
    assert SymbolTable().resolve('D_80140824_raw_slot_03') is None


def test_the_segments_are_read_only_when_a_name_needs_them():
    read = []
    table = SymbolTable([Symbol('known', 0x80000000)], lambda: read.append(1) or SCOPES)
    assert table.resolve('known') and table.resolve('D_80000010') and table.resolve('other') is None and read == []
    assert table.resolve('D_80140820_raw_slot_03') and table.resolve('D_80140824_raw_slot_03') and read == [1]


def test_only_names_shaped_like_an_overlays_count_as_automatic():
    for name in ('D_80140820', 'D_80140820_ovl_01', 'D_80140820_raw_slot_03', 'func_80140820_code_80140000_1000',
                 'jtbl_80140820_packed_overlay_EE2870'):
        assert address_name(name)[1] == '80140820'
    for name in ('gPlayer', 'D_80140820_backup', 'D_80140820_', 'data_1_raw_slot_03', 'code_80140000_1000'):
        assert address_name(name) is None


def test_the_engines_table_reads_the_projects_segments_and_their_bss(tmp_path):
    import threading

    import yaml

    from decompnet.app.engine.core import Core
    from decompnet.store import Store

    (tmp_path / 'rom.z64').write_bytes(bytes(0x7000))
    recorded = [vars(s) for s in split.segments_from_config_data(SPLIT)]
    store = Store(tmp_path / 'a.db')
    with store.tx() as db:
        db.execute("INSERT INTO projects(id,slug,root,config) VALUES(1,'p',?,?)", (str(tmp_path), json.dumps(
            {'kind': 'rom', 'platform': 'n64', 'rom': {'file': 'rom.z64'}, 'segments': recorded})))
    def engine():
        core = Core.__new__(Core)
        core.__dict__.update(_judged_symbols=threading.local(), _sym_override={}, _syms={}, _roms={},
                             project_store=lambda _: store)
        return core
    # without its split configuration, the recorded segments still say where each one's file bytes are
    table = engine().symbols(1)
    assert table.resolve('D_80140820_raw_slot_03') == 0x80140820 and table.resolve('D_80143400_raw_slot_03') is None
    (tmp_path / 'game.yaml').write_text(yaml.safe_dump(SPLIT))
    table = engine().symbols(1)
    assert table.resolve('D_80143400_raw_slot_03') == 0x80143400 and table.scopes == SCOPES


def _loads(name):
    """An object whose function loads `name`: lui $v0,%hi / lw $v0,%lo / jr $ra / nop."""
    from .test_export_standalone import _mips_object
    words = struct.pack('>IIII', 0x3C020000, 0x8C420000, 0x03E00008, 0)
    return _mips_object(words, [('f', 0, 16, 0x12), (name, 0, 0, 0x10, 0)], [(0, 2, 5), (4, 2, 6)])


@pytest.mark.parametrize('name,address,exact', [
    ('D_80140820_raw_slot_03', 0x80140820, True), ('D_80140824_raw_slot_03', 0x80140820, False),
    ('D_80140820_foo', 0x80140820, False)])
def test_the_judge_links_the_name_the_assembly_shows_and_still_compares_bytes(name, address, exact):
    code = struct.pack('>IIII', 0x3C028014, 0x8C420000 | address & 0xFFFF, 0x03E00008, 0)
    target = match.RomTarget('f', 0x80120000, code, [(0, 5, address), (4, 6, address)])
    result = match.link(_loads(name), 'f', target, SymbolTable(scopes=SCOPES), lambda *_: None)
    assert result.exact is exact
    assert bool(result.problems) is name.endswith('_foo')


def test_an_exports_segments_give_the_same_names():
    built = [{'name': 'raw_slot_03', 'kind': 'code', 'start': 0x2000, 'end': 0x5000, 'vram': 0x80140000,
              'bss_vram': 0x80143000, 'bss_size': 0x800}, {'name': 'assets', 'kind': 'raw', 'start': 0x6000}]
    assert layout_scopes(built) == {'raw_slot_03': SCOPES['raw_slot_03']}


def test_an_export_links_a_name_of_any_segment():
    """Only `_code_<address>` suffixes were known: C using D_80140820_raw_slot_03 left the export an undefined symbol."""
    from decompnet.rom.export import _auto_addresses
    text = 'extern s32 D_80140820_raw_slot_03, D_80140824_foo; s32 f(void) { return D_80140820_raw_slot_03; }'
    assert _auto_addresses([text], set(), ['raw_slot_03', 'raw_slot_3']) == {'D_80140820_raw_slot_03': 0x80140820}
    assert _auto_addresses([text], {'D_80140820_raw_slot_03'}, ['raw_slot_03']) == {}


def test_repairs_read_the_address_in_an_overlays_name():
    from decompnet.app.addend_repairs import variants as addends
    from decompnet.app.address_repairs import variants as addresses
    from decompnet.app.global_addresses import alias_variant, expression
    from decompnet.app.repair_mappings import source_symbols
    wrong, right = 'D_80140810_raw_slot_03', 'D_80140820_raw_slot_03'
    assert expression(f'%lo({right}+4)($v0)') == (right, 0x80140820, 4)
    rows = [('i', f'lui $v0, %hi({right})', f'lui $v0, %hi({wrong})'),
            ('i', f'lw $v0, %lo({right})($v0)', f'lw $v0, %lo({wrong})($v0)')]
    assert f'return {right};' in addresses(f'return {wrong};', {'rows': rows}, {}, True, set())
    assert alias_variant(f'return {wrong};', {'rows': rows}) == 'return D_80140820;'
    rows = [('i', f'lui $v0, %hi({right})', f'lui $v0, %hi({right}+4)'),
            ('i', 'addiu $v0, $v0, 0x828', f'addiu $v0, $v0, %lo({right}+4)')]
    assert addends(f'return {right} + 4;', {'rows': rows}) == [f'return {right} + 8;']
    table = source_symbols(SymbolTable(scopes=SCOPES), f'{right}; D_80140820_foo;')
    assert list(table.by_name) == [right] and table.resolve(wrong) == 0x80140810


def test_an_overlays_name_is_not_one_somebody_chose():
    from decompnet.app.named_donors import meaningful
    from decompnet.app.regional import generated
    assert generated('D_80140820_raw_slot_03') and not meaningful('D_80140820_raw_slot_03')
    assert not generated('D_80140820_backup') and meaningful('gRaceTimer')


def test_a_draft_gets_an_overlays_jump_table():
    from decompnet.app.draft_data import jump_table_extent
    cases = [0x80140010, 0x80140020]
    read = lambda address, size: struct.pack('>2I', *cases)[address - 0x80140800:][:size] or None
    assert jump_table_extent('jtbl_80140800_raw_slot_03', read, set(cases), '>') == (0x80140800, 8)
    assert jump_table_extent('D_80140800_raw_slot_03', read, set(cases), '>') is None


def test_the_rust_judges_get_the_segments():
    from decompnet.rom.verifier_link import PackReader
    net = SimpleNamespace(cfg=lambda _: {'rom': {'file': 'rom.z64'}, 'segments': []})
    inputs = PackReader(net, {'root': '/nonexistent', 'slug': 'p'}, None).base_inputs(SymbolTable(scopes=SCOPES))
    assert json.loads(json.dumps(inputs))['scopes']['raw_slot_03'] == [0x80140000, 0x80143800]
