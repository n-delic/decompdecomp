"""Indirect execution evidence must identify both the caller and the complete target."""
import struct

from decompnet.consoles.n64.runtime_indirect import captured_call


def words(*items):
    return struct.pack(f'>{len(items)}I', *items)


def fixture():
    image = bytearray(0x5000)
    caller = words(0x27bdfff0, 0x0040f809, 0, 0x03e00008, 0x27bd0010)
    body = words(0x27bdfff0, *[0x24020001+i for i in range(30)], 0x03e00008, 0x27bd0010)
    image[0x1000:0x1000+len(caller)] = caller
    image[0x2000:0x2000+len(body)] = body
    ram = bytearray(0x5000)
    ram[0x1000:0x1000+len(caller)] = caller
    ram[0x2000:0x2000+len(body)] = body
    registers = [0]*32
    registers[2] = 0xffffffff80002000
    return bytes(image), bytes(ram), registers, [(0x1000, 0x1000+len(caller), 0x80001000)], len(body)


def test_captured_call_validates_caller_target_and_mapping():
    image, ram, registers, callers, size = fixture()
    result = captured_call(image, ram, 0x80001004, registers, callers)
    assert result['body'] == (0x2000, 0x2000+size, 0x80002000)
    assert result['call_site'] == 0x80001004
    assert result['caller'] == callers[0]


def test_reject_unmatched_callers_targets_and_ambiguous_source():
    image, ram, registers, callers, _ = fixture()
    altered = bytearray(ram); altered[0x1000] ^= 1
    assert captured_call(image, bytes(altered), 0x80001004, registers, callers) is None
    altered = bytearray(ram); altered[0x2000+128] ^= 1
    assert captured_call(image, bytes(altered), 0x80001004, registers, callers) is None
    assert captured_call(image, ram, 0x80001004, registers, [(0x1000, 0x1008, 0x80001000)]) is None
    registers[2] += 4
    assert captured_call(image, ram, 0x80001004, registers, callers) is None
    registers[2] -= 4
    duplicate = bytearray(image); duplicate[0x3000:0x3080] = image[0x2000:0x2080]
    assert captured_call(bytes(duplicate), ram, 0x80001004, registers, callers) is None


def test_negative_cache_watches_the_unmatched_head_and_all_callers():
    from decompnet.consoles.n64.runtime_indirect import _negative_watches

    image, ram, registers, callers, _ = fixture()
    altered = bytearray(ram)
    altered[0x2000] ^= 1
    assert captured_call(image, bytes(altered), 0x80001004, registers, callers) is None
    ranges = _negative_watches(image, bytes(altered), 0x80001004, 0x80002000,
                               [(address, hi-lo) for lo, hi, address in callers])
    watched = {at for start, size in ranges for at in range(start, start+size)}
    assert set(range(0x1000, 0x1014)) <= watched
    assert set(range(0x2000, 0x2080)) <= watched
    saved = [bytes(altered[start:start+size]) for start,size in ranges]
    altered[0x2000] ^= 1
    assert captured_call(image, bytes(altered), 0x80001004, registers, callers) is not None
    assert any(bytes(altered[start:start+size]) != old for (start,size),old in zip(ranges,saved))


def test_negative_cache_watches_the_first_mismatch_beyond_a_matched_bank():
    from decompnet.consoles.n64.runtime_indirect import _negative_watches

    image, ram, registers, callers, _ = fixture()
    altered = bytearray(ram)
    altered[0x2080] ^= 1
    assert captured_call(image, bytes(altered), 0x80001004, registers, callers) is None
    ranges = _negative_watches(image, bytes(altered), 0x80001004, 0x80002000,
                               [(address, hi-lo) for lo, hi, address in callers])
    assert any(start <= 0x2080 < start+size for start,size in ranges)
    saved = [bytes(altered[start:start+size]) for start,size in ranges]
    altered[0x2080] ^= 1
    assert any(bytes(altered[start:start+size]) != old for (start,size),old in zip(ranges,saved))
    assert captured_call(image, bytes(altered), 0x80001004, registers, callers) is not None


def test_negative_cache_invalidates_when_the_caller_overlay_changes():
    from decompnet.consoles.n64.runtime_indirect import _negative_watches

    image, ram, registers, callers, _ = fixture()
    altered = bytearray(ram)
    altered[0x1000] ^= 1
    assert captured_call(image, bytes(altered), 0x80001004, registers, callers) is None
    ranges = _negative_watches(image, bytes(altered), 0x80001004, 0x80002000,
                               [(address, hi-lo) for lo, hi, address in callers])
    saved = [bytes(altered[start:start+size]) for start,size in ranges]
    altered[0x1000] ^= 1
    assert any(bytes(altered[start:start+size]) != old for (start,size),old in zip(ranges,saved))
    assert captured_call(image, bytes(altered), 0x80001004, registers, callers) is not None


def test_co_resident_callee_requires_a_unique_complete_matching_body():
    from decompnet.consoles.n64.runtime_indirect import resident_callees

    image = bytearray(0x5000)
    # Both banks may use different cartridge-to-RAM offsets.
    source = words(0x0c000800, 0, 0x03e00008, 0)
    target = words(0x24020001, 0x03e00008, 0)
    image[0x1000:0x1010] = source
    image[0x3000:0x300c] = target
    ram = bytearray(0x4000)
    ram[0x1000:0x1010] = source
    ram[0x2000:0x200c] = target
    body = (0x1000, 0x1010, 0x80001000)
    callee = (0x3000, 0x300c, 0x80002000)
    assert resident_callees(bytes(image), bytes(ram), body, [callee]) == [callee]
    changed = bytearray(ram); changed[0x2008] ^= 1
    assert resident_callees(bytes(image), bytes(changed), body, [callee]) == []
    image[0x3100:0x310c] = target
    assert resident_callees(bytes(image), bytes(ram), body, [callee, (0x3100, 0x310c, 0x80002000)]) == []


def test_captured_switch_requires_the_runtime_matched_table():
    image, ram, registers, callers, _ = fixture()
    image, ram = bytearray(image), bytearray(ram)
    body = words(0x27bdfff0, 0x2c820002, 0x10400007, 0, 0x00041080, 0x3c018000,
                 0x00220821, 0x8c222100, 0x00400008, 0,
                 0x24020000, 0x03e00008, 0x27bd0010,
                 0x24020001, 0x03e00008, 0x27bd0010,
                 0x24020002, 0x03e00008, 0x27bd0010)
    table = words(0x80002034, 0x80002040)
    image[0x2000:0x2000+len(body)] = body
    image[0x2100:0x2108] = table
    ram[0x2000:0x2000+len(body)] = body
    ram[0x2100:0x2108] = table
    result = captured_call(bytes(image), bytes(ram), 0x80001004, registers, callers)
    assert result is not None and result['body'] == (0x2000, 0x2000+len(body), 0x80002000)
    ram[0x2103] ^= 4
    assert captured_call(bytes(image), bytes(ram), 0x80001004, registers, callers) is None


def test_call_sites_retains_each_overlay_owner_without_truncating(monkeypatch):
    from decompnet.arch import mips_indirect
    from decompnet.consoles.n64.runtime_indirect import call_sites

    functions = [dict(name='a', rom=0x1000, vram=0x80002000, size=16),
                 dict(name='b', rom=0x2000, vram=0x80002000, size=16)]
    traced = [dict(function='a', address=0x80002004), dict(function='b', address=0x80002004)]
    def trace(image, rows, order, **kwargs):
        assert kwargs['full_scan'] is True
        return traced, False
    monkeypatch.setattr(mips_indirect, 'calls', trace)
    result, incomplete = call_sites(bytes(0x4000), functions)
    assert not incomplete
    assert result == {0x80002004: [(0x1000, 0x1010, 0x80002000), (0x2000, 0x2010, 0x80002000)]}


def test_observation_keeps_all_sites_and_reports_incomplete_runs(monkeypatch, tmp_path):
    from types import SimpleNamespace

    from decompnet.consoles.n64 import emulator, runtime_indirect

    image, ram, registers, callers, size = fixture()
    monkeypatch.setattr(runtime_indirect, 'call_sites', lambda *args, **kwargs: ({0x80001004: callers}, False))
    runs = []
    def run(path, vis, **kwargs):
        runs.append((vis, kwargs['inputs'], kwargs['breaks']))
        kwargs['on_call'](0x80001004, 100, registers, ram)
        kwargs['on_call'](0x80001004, 101, registers, ram)
        return SimpleNamespace(vis=vis if len(runs) == 1 else 120, timed_out=len(runs) == 2)
    monkeypatch.setattr(emulator, 'run', run)
    functions = [dict(name='caller', rom=0x1000, size=20, vram=0x80001000)]
    messages = []
    result = runtime_indirect.observe(tmp_path/'game.z64', image, iter(functions), messages.append,
                                      scenarios=[(200, '', 0), (300, '20:START', 20)])
    assert runs == [(200, '', [0x80001004]), (300, '20:START', [0x80001004])]
    assert not result['complete'] and len(result['observations']) == 1
    assert result['observations'][0]['body'] == (0x2000, 0x2000+size, 0x80002000)
    assert any('later states remain unchecked' in message for message in messages)


def test_observation_caches_rom_head_but_rechecks_changed_ram(monkeypatch, tmp_path):
    from types import SimpleNamespace

    from decompnet.consoles.n64 import emulator, runtime_indirect

    image, ram, registers, callers, size = fixture()
    class CountedImage(bytes):
        searches = 0

        def find(self, *args):
            self.searches += 1
            return super().find(*args)

    image = CountedImage(image)
    monkeypatch.setattr(runtime_indirect, 'call_sites', lambda *args, **kwargs: ({0x80001004: callers}, False))
    def run(path, vis, **kwargs):
        callback = kwargs['on_call']
        altered = bytearray(ram)
        altered[0x2080] ^= 1
        callback(0x80001004, 100, registers, bytes(altered))
        callback(0x80001004, 101, registers, ram)
        return SimpleNamespace(vis=vis, timed_out=False)
    monkeypatch.setattr(emulator, 'run', run)
    functions = [dict(name='caller', rom=0x1000, size=20, vram=0x80001000)]
    result = runtime_indirect.observe(tmp_path/'game.z64', image, functions, scenarios=[(200, '', 0)])
    assert image.searches == 2  # one unique-location lookup, reused for both captures
    assert result['observations'][0]['body'] == (0x2000, 0x2000+size, 0x80002000)


def test_observation_pages_every_breakpoint_without_dropping_sites(monkeypatch, tmp_path):
    from types import SimpleNamespace

    from decompnet.consoles.n64 import emulator, runtime_indirect

    sites = {0x80001000+4*i: [] for i in range(4100)}
    monkeypatch.setattr(runtime_indirect, 'call_sites', lambda *args, **kwargs: (sites, False))
    pages = []
    def run(path, vis, **kwargs):
        pages.append(kwargs['breaks'])
        return SimpleNamespace(vis=vis, timed_out=False)
    monkeypatch.setattr(emulator, 'run', run)
    result = runtime_indirect.observe(tmp_path/'game.z64', bytes(64), [], scenarios=[(1, '', 0)])
    assert result == dict(observations=[], complete=True)
    assert [len(page) for page in pages] == [4096, 4]
    assert [pc for page in pages for pc in page] == sorted(sites)


def test_observation_retries_boot_with_expansion_pak(monkeypatch, tmp_path):
    from types import SimpleNamespace

    from decompnet.consoles.n64 import emulator, runtime_indirect

    monkeypatch.setattr(runtime_indirect, 'call_sites', lambda *args, **kwargs: ({0x80001000: []}, False))
    attempts = []

    def run(_path, vis, **kwargs):
        attempts.append(kwargs.get('expansion_pak', False))
        if len(attempts) == 1:
            return SimpleNamespace(vis=0, timed_out=True, dumps={})
        return SimpleNamespace(vis=vis, timed_out=False)

    monkeypatch.setattr(emulator, 'run', run)
    result = runtime_indirect.observe(tmp_path/'game.z64', bytes(64), [], scenarios=[(200, '', 0)])
    assert attempts == [False, True]
    assert result['complete']


def test_native_cache_only_skips_exact_watched_call_contexts(tmp_path):
    import shutil
    import subprocess
    from pathlib import Path

    import pytest

    compiler = shutil.which('cc')
    if compiler is None:
        pytest.skip('A C compiler is needed to check the emulator call cache.')
    header = Path(__file__).resolve().parents[1]/'src/decompnet/consoles/n64/emulator'
    source = tmp_path/'cache.c'
    source.write_text('''
#include <assert.h>
#include "call_cache.h"
int main(void) {
    unsigned char ram[1024] = {0};
    uint32_t ranges[] = {0x100, 16, 0x300, 16};
    remember_call(1, 2, ram, sizeof ram, ranges, 2);
    assert(cached_call(1, 2, ram));
    assert(!cached_call(1, 3, ram));
    assert(!cached_call(4, 2, ram));
    ram[0x200] = 1; /* Unrelated game state does not change this finding. */
    assert(cached_call(1, 2, ram));
    ram[0x104] = 1; /* Caller or target bytes changed. */
    assert(!cached_call(1, 2, ram));
    remember_call(1, 2, ram, sizeof ram, ranges, 2);
    assert(cached_call(1, 2, ram));
    ram[0x304] = 1; /* A watched table or co-resident callee changed. */
    assert(!cached_call(1, 2, ram));
    clear_call_cache();
    uint32_t invalid[] = {1020, 8};
    remember_call(1, 2, ram, sizeof ram, invalid, 1);
    assert(!cached_call(1, 2, ram));
    clear_call_cache();
    return 0;
}
''')
    executable = tmp_path/'cache'
    subprocess.run([compiler, '-std=c11', '-I', str(header), str(source), '-o', str(executable)],
                   check=True, capture_output=True, timeout=30)
    subprocess.run([str(executable)], check=True, capture_output=True, timeout=30)


def test_observation_watches_callers_banks_and_alternative_callees(monkeypatch, tmp_path):
    from types import SimpleNamespace

    from decompnet.consoles.n64 import emulator, runtime_indirect

    image, ram, registers, callers, _ = fixture()
    image, ram = bytearray(image), bytearray(ram)
    body = words(0x27bdffe0, 0xafbf001c, 0x0c000c00, 0,
                 *[0x24020001+i for i in range(30)], 0x8fbf001c, 0x03e00008, 0x27bd0020)
    callee = words(0x24020001, 0x03e00008, 0)
    image[0x2000:0x2000+len(body)] = body
    ram[0x2000:0x2000+len(body)] = body
    image[0x4000:0x400c] = callee
    ram[0x3000:0x300c] = callee
    monkeypatch.setattr(runtime_indirect, 'call_sites', lambda *args, **kwargs: ({0x80001004: callers}, False))
    watches = []
    def run(path, vis, **kwargs):
        callback = kwargs['on_call']
        watches.extend(callback(0x80001004, 100, registers, bytes(ram)))
        altered = bytearray(ram); altered[0x3000] ^= 1
        callback(0x80001004, 101, registers, bytes(altered))
        return SimpleNamespace(vis=vis, timed_out=False)
    monkeypatch.setattr(emulator, 'run', run)
    functions = [dict(name='caller', rom=0x1000, size=20, vram=0x80001000),
                 dict(name='callee', rom=0x4000, size=12, vram=0x80003000)]
    result = runtime_indirect.observe(tmp_path/'game.z64', bytes(image), functions, scenarios=[(200, '', 0)])
    assert result['complete'] and len(result['observations']) == 2
    assert [len(item['co_resident']) for item in result['observations']] == [1, 0]
    for offset in (0x1004, 0x2000, 0x3000):
        assert any(start <= offset < start+size for start, size in watches)


def test_scope_plan_merges_connected_slots_without_touching_residents():
    from decompnet.consoles.n64.runtime_indirect import scope_plan
    from decompnet.rom.split import Segment

    segments = [Segment('a', 0x1000, 0x1100, 0x80002000, 'a'),
                Segment('a-tail', 0x1100, 0x1200, 0x80003000, 'a'),
                Segment('b', 0x2000, 0x2100, 0x80002080, 'b'),
                Segment('other', 0x3000, 0x3100, 0x80005000, 'other')]
    config = dict(segments=[dict(name=s.name, type='code', start=s.rom_start, exclusive_ram_id=s.exclusive_ram_id,
                                 subsegments=[]) for s in segments])
    plan = scope_plan((0x4000, 0x4100, 0x80002040), segments, config)
    assert plan == dict(scope='a', changes={0x2000: ('b', 'a')})
    # A resident or an explicit BSS makes the entire proposal review-only.
    segments.append(Segment('resident', 0x5000, 0x5100, 0x800020c0, ''))
    assert scope_plan((0x4000, 0x4100, 0x80002040), segments, config) is None
    segments.pop()
    config['segments'][2]['bss_size'] = 16
    assert scope_plan((0x4000, 0x4100, 0x80002040), segments, config) is None


def test_scope_plan_is_applied_atomically_only_to_the_checked_layout():
    import pytest

    from decompnet.consoles.n64.runtime_indirect import apply_scope_plan

    plan = dict(scope='merged', changes={0x1000: ('a', 'merged'), 0x2000: ('b', 'merged')})
    config = dict(segments=[dict(start=0x1000, exclusive_ram_id='a'),
                            dict(start=0x2000, exclusive_ram_id='changed')])
    with pytest.raises(ValueError, match='scope changed'):
        apply_scope_plan(config, plan)
    assert config['segments'][0]['exclusive_ram_id'] == 'a'
    config['segments'][1]['exclusive_ram_id'] = 'b'
    apply_scope_plan(config, plan)
    assert [s['exclusive_ram_id'] for s in config['segments']] == ['merged', 'merged']


def test_observation_static_identity_is_rechecked_before_staging():
    from decompnet.consoles.n64.runtime_indirect import validated_observations

    image, ram, registers, callers, _ = fixture()
    captured = captured_call(image, ram, 0x80001004, registers, callers)
    assert validated_observations(image, [captured], callers) == [captured]
    assert not validated_observations(image, [captured], [])
    altered = bytearray(image); altered[0x1007] ^= 1
    assert not validated_observations(bytes(altered), [captured], callers)
    assert not validated_observations(image, [{**captured, 'body': (0x2000, 0x2040, 0x80002000)}], callers)
