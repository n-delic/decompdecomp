"""Overlays share load addresses, but helper verification must use the caller's ROM mapping."""

from types import SimpleNamespace

import pytest

from decompnet.app.engine.core import Core
from decompnet.app.engine.judging import JudgeMixin
from decompnet.network import NetworkError
from decompnet.rom.split import Segment


def engine(segments=None):
    net = object.__new__(Core)
    net._roms = {1: (b"AAAABBBBCCCCDDDDshared!!", segments or [
        Segment("first", 0, 8, 0x1000),
        Segment("second", 8, 16, 0x1000),
        Segment("resident", 16, 24, 0x2000),
    ])}
    return net


def caller(offset=12):
    return {"name": "caller", "vram": 0x1004, "size": 4, "rom_offset": offset}


@pytest.mark.parametrize("reverse", [False, True])
def test_caller_mapping_selects_helpers_independent_of_segment_order(reverse):
    net = engine()
    if reverse:
        net._roms[1][1].reverse()
    read = net.reader({"id": 1}, caller())
    assert read(0x1000, 4) == b"CCCC"
    assert read(0x1004, 4) == b"DDDD"
    assert read(0x2000, 8) == b"shared!!"
    assert read(0x3000, 4) is None


def test_two_callers_do_not_share_cached_overlay_selection():
    net = engine()
    first = net.reader({"id": 1}, caller(4))
    second = net.reader({"id": 1}, caller(12))
    assert first(0x1000, 4) == b"AAAA"
    assert second(0x1000, 4) == b"CCCC"
    assert first(0x1000, 4) == b"AAAA"


@pytest.mark.parametrize("offset", [None, 100])
def test_unknown_caller_mapping_cannot_skip_or_guess_verification(offset):
    read = engine().reader({"id": 1}, caller(offset))
    with pytest.raises(NetworkError, match="multiple ROM overlays"):
        read(0x1000, 4)


def test_ambiguous_data_outside_caller_overlay_is_rejected():
    net = engine()
    net._roms[1][1].extend([Segment("other-a", 0, 4, 0x3000), Segment("other-b", 8, 12, 0x3000)])
    with pytest.raises(NetworkError, match="multiple ROM overlays"):
        net.reader({"id": 1}, caller())(0x3000, 4)


def test_caller_scope_and_mapping_select_a_disjoint_overlay_sibling():
    net = engine([Segment('head',0,4,0x1000,'slot'),Segment('tail',4,8,0x1004,'slot'),
                  Segment('other',8,12,0x1004,'slot')])
    assert net.reader({'id':1},caller(0))(0x1004,4) == b'BBBB'
    net._roms[1][1][1].exclusive_ram_id = 'different'
    with pytest.raises(NetworkError,match='multiple ROM overlays'):
        net.reader({'id':1},caller(0))(0x1004,4)


def test_duplicate_mapping_is_not_ambiguous():
    net = engine([Segment("one", 0, 8, 0x1000), Segment("alias", 0, 8, 0x1000)])
    assert net.reader({"id": 1}, caller(4))(0x1000, 4) == b"AAAA"


def test_address_only_reader_keeps_existing_behavior():
    assert engine().reader({"id": 1})(0x1000, 4) == b"AAAA"


@pytest.mark.parametrize("helper", [b"CCCC", b"AAAA"])
def test_judge_passes_caller_context_and_does_not_accept_foreign_helper(helper):
    net = engine()
    def link(obj, name, target, symbols, read):
        exact = obj == read(0x1000, 4)
        return SimpleNamespace(candidate=obj, exact=exact, problems=[] if exact else ["helper differs"])
    net.is_rom = lambda proj: True
    net.console = lambda proj: SimpleNamespace(link_function=link)
    net._rom_target = lambda fn: None
    net.symbols = lambda project_id: None
    candidate, exact, problems = JudgeMixin._evaluate(net, caller(), {"id": 1}, helper)
    assert candidate == helper
    assert exact == (helper == b"CCCC")
    assert bool(problems) == (not exact)


def test_runtime_bank_selects_the_callers_observed_original_bytes(tmp_path):
    import hashlib

    rom = b'AAAABBBBCCCCDDDD'
    net = engine([Segment('owner', 0, 8, 0x1000, 'slot'), Segment('other', 12, 16, 0x1008, 'slot')])
    net._roms[1] = (rom, net._roms[1][1])
    spec = dict(image_sha1=hashlib.sha1(rom).hexdigest(), contexts=[dict(
        body=[0, 4, 0x1000], bank=[0, 12, 0x1000])])
    net.cfg = lambda proj: dict(rom=dict(sha1='unused'), runtime_memory=spec)
    proj = {'id': 1, 'root': str(tmp_path)}
    fn = dict(name='entry', rom_offset=0, vram=0x1000, size=4)
    assert net.reader(proj, fn)(0x1008, 4) == b'CCCC'
    # Evidence is bound to this exact function and cannot silently affect another.
    assert net.reader(proj, dict(fn, size=8))(0x1008, 4) == b'DDDD'


def test_runtime_bank_hash_is_rechecked_after_the_rom_cache_is_reloaded(tmp_path):
    import hashlib

    rom = b'AAAABBBBCCCCDDDD'
    path = tmp_path/'rom.z64'; path.write_bytes(rom)
    spec = dict(image_sha1=hashlib.sha1(rom).hexdigest(), contexts=[dict(
        body=[0, 4, 0x1000], bank=[0, 12, 0x1000])])
    net = object.__new__(Core)
    net._roms = {}
    net.cfg = lambda proj: dict(rom=dict(file='rom.z64', sha1='unused'), runtime_memory=spec,
                                segments=[vars(Segment('owner', 0, 8, 0x1000, 'slot'))])
    proj = {'id': 1, 'root': str(tmp_path)}
    fn = dict(name='entry', rom_offset=0, vram=0x1000, size=4)
    assert net.reader(proj, fn)(0x1008, 4) == b'CCCC'
    path.write_bytes(b'AAAABBBBXXXXDDDD')
    net._roms.pop(1)
    with pytest.raises(NetworkError, match='another image'):
        net.reader(proj, fn)
