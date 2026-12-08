"""Unit tests verifying bounded LRU / byte-budget caps on in-process memory caches."""

from __future__ import annotations

import json
from collections import OrderedDict
from types import SimpleNamespace

from decompnet import network as network_module
from decompnet import store as store_module
from decompnet.app import context_trim, deep_judge_plan, regional, reuse_donors, similar_matches, twins
from decompnet.app.engine import core as engine_core
from decompnet.consoles import pc as pc_console
from decompnet.forks import project as fork_project


def test_core_rom_cache_respects_count_and_byte_budget_with_lru(tmp_path, monkeypatch):
    monkeypatch.setattr(engine_core, 'MAX_ROMS', 3)
    monkeypatch.setattr(engine_core, 'MAX_ROM_BYTES', 250)

    class StubCore(engine_core.Core):
        def __init__(self):
            self._roms = OrderedDict()
            self._runtime_memory_hashes = {}

        @staticmethod
        def cfg(proj):
            return {'rom': {'file': proj['file']}, 'segments': []}

    core = StubCore()
    projs = []
    for i in range(4):
        f = tmp_path / f'rom{i}.bin'
        f.write_bytes(bytes([i]) * 100)
        projs.append({'id': i + 1, 'root': str(tmp_path), 'file': f.name})

    # Load 1 and 2 (200 bytes <= 250)
    core._rom(projs[0])
    core._runtime_memory_hashes[1] = 'hash1'
    core._rom(projs[1])
    core._runtime_memory_hashes[2] = 'hash2'
    assert list(core._roms.keys()) == [1, 2]

    # Touch 1 so 2 becomes oldest
    core._rom(projs[0])
    assert list(core._roms.keys()) == [2, 1]

    # Loading 3 pushes total to 300 > 250, evicting 2 (oldest) and its runtime hash
    core._rom(projs[2])
    assert list(core._roms.keys()) == [1, 3]
    assert 2 not in core._runtime_memory_hashes
    assert 1 in core._runtime_memory_hashes

    # A single ROM larger than MAX_ROM_BYTES is still retained while active
    big = tmp_path / 'big.bin'
    big.write_bytes(b'\xaa' * 400)
    big_proj = {'id': 99, 'root': str(tmp_path), 'file': big.name}
    core._rom(big_proj)
    assert list(core._roms.keys()) == [99]


def test_core_lru_put_evicts_oldest():
    cache = OrderedDict()
    for i in range(5):
        engine_core._lru_put(cache, i, f'v{i}', limit=3)
    assert list(cache.keys()) == [2, 3, 4]
    # Re-touching 2 moves it to MRU so 3 is evicted next
    engine_core._lru_put(cache, 2, 'v2', limit=3)
    engine_core._lru_put(cache, 5, 'v5', limit=3)
    assert list(cache.keys()) == [4, 2, 5]


def test_deep_judge_plan_include_caches_lru_keep_on_disk_dirs(tmp_path, monkeypatch):
    deep_judge_plan.clear_caches()
    monkeypatch.setattr(deep_judge_plan, '_MAX_BASE_INCLUDE_CACHE', 2)
    monkeypatch.setattr(deep_judge_plan, '_MAX_INCLUDE_CACHE', 2)
    try:
        dirs = []
        for i in range(3):
            d = tmp_path / f'inc_{i}'
            d.mkdir()
            (d / 'a.h').write_text(f'#define X {i}\n', encoding='utf-8')
            dirs.append(d)

        staged = [deep_judge_plan._staged_include_dir([d], f'extern int f{i}(void);\n') for i, d in enumerate(dirs)]
        assert len(deep_judge_plan._BASE_INCLUDE_CACHE) == 2
        assert len(deep_judge_plan._INCLUDE_CACHE) == 2
        # Evicted on-disk dirs remain readable for any in-flight turn until process exit
        for i, path in enumerate(staged):
            assert (path / 'context.h').is_file()
            assert f'f{i}' in (path / 'context.h').read_text(encoding='utf-8')
    finally:
        deep_judge_plan.clear_caches()


def test_deep_judge_plan_inputs_cache_respects_count_and_byte_budget(monkeypatch):
    deep_judge_plan.clear_caches()
    monkeypatch.setattr(deep_judge_plan, '_MAX_INPUTS_CACHE', 3)
    monkeypatch.setattr(deep_judge_plan, '_MAX_INPUTS_CACHE_BYTES', 200)
    try:
        net = object()

        def make_syms(prefix, count):
            by_name = {f'{prefix}_{i}': SimpleNamespace(address=0x80000000 + i * 4, size=4) for i in range(count)}
            return SimpleNamespace(by_name=by_name, by_addr={})

        s1 = make_syms('a', 3)
        s2 = make_syms('b', 3)
        s3 = make_syms('c', 3)
        p1 = {'id': 1, 'root': '/tmp/p1', 'config': '{}'}
        p2 = {'id': 2, 'root': '/tmp/p2', 'config': '{}'}
        p3 = {'id': 3, 'root': '/tmp/p3', 'config': '{}'}

        deep_judge_plan._project_inputs(net, p1, {}, 'arm', s1)
        deep_judge_plan._project_inputs(net, p2, {}, 'arm', s2)
        # Touch p1 so p2 is LRU
        deep_judge_plan._project_inputs(net, p1, {}, 'arm', s1)
        deep_judge_plan._project_inputs(net, p3, {}, 'arm', s3)

        keys = [k[1] for k in deep_judge_plan._INPUTS_CACHE.keys()]
        assert len(keys) <= 2
        assert 3 in keys
        assert 2 not in keys
    finally:
        deep_judge_plan.clear_caches()


def test_context_trim_verify_cache_lru_and_byte_budget(monkeypatch):
    context_trim.clear_cache()
    monkeypatch.setattr(context_trim, '_MAX_VERIFY_CACHE', 4)
    monkeypatch.setattr(context_trim, '_MAX_VERIFY_CACHE_BYTES', 250)
    try:
        context_trim._store_verify(('k1',), 'a' * 100)
        context_trim._store_verify(('k2',), 'b' * 100)
        assert list(context_trim._VERIFY_CACHE.keys()) == [('k1',), ('k2',)]
        assert context_trim._VERIFY_CACHE_BYTES == 200

        # Inserting k3 exceeds 250 bytes -> evicts k1
        context_trim._store_verify(('k3',), 'c' * 100)
        assert list(context_trim._VERIFY_CACHE.keys()) == [('k2',), ('k3',)]
        assert context_trim._VERIFY_CACHE_BYTES == 200

        # A single entry larger than the budget still stays cached (at least 1 entry)
        context_trim._store_verify(('big',), 'z' * 400)
        assert list(context_trim._VERIFY_CACHE.keys()) == [('big',)]
        assert context_trim._VERIFY_CACHE_BYTES == 400
    finally:
        context_trim.clear_cache()


def test_twins_prints_cache_lru(tmp_path, monkeypatch):
    with twins._PRINTS_CACHE_LOCK:
        twins._PRINTS_CACHE.clear()
    monkeypatch.setattr(twins, '_MAX_PRINTS_CACHE', 2)
    try:
        files = []
        for i in range(3):
            p = tmp_path / f'twins_{i}.json'
            p.write_text(json.dumps({'_v': 10, f'u{i}': {}}), encoding='utf-8')
            files.append(p)

        twins._read_prints_cache(files[0])
        twins._read_prints_cache(files[1])
        # Touch files[0] so files[1] is oldest
        twins._read_prints_cache(files[0])
        twins._read_prints_cache(files[2])

        with twins._PRINTS_CACHE_LOCK:
            keys = list(twins._PRINTS_CACHE.keys())
        assert keys == [str(files[0]), str(files[2])]
    finally:
        with twins._PRINTS_CACHE_LOCK:
            twins._PRINTS_CACHE.clear()


def test_network_last_diffs_lru(tmp_path, monkeypatch):
    monkeypatch.setattr(network_module, 'MAX_LAST_DIFFS', 3)
    net = network_module.Network(tmp_path / 'net.db')
    try:
        for i in range(5):
            net.keep_diff(1, i, [f'row{i}'], 'legend')
        assert list(net._last_diffs.keys()) == [(1, 2), (1, 3), (1, 4)]
        # Re-recording (1, 2) moves it to MRU so (1, 3) is evicted next
        net.keep_diff(1, 2, ['row2-new'], 'legend')
        net.keep_diff(1, 5, ['row5'], 'legend')
        assert list(net._last_diffs.keys()) == [(1, 4), (1, 2), (1, 5)]
    finally:
        net.store.close_readers()
        net.store.conn.close()


def test_fork_config_and_pc_entries_and_regional_plans_are_bounded(tmp_path, monkeypatch):
    with fork_project._CONFIG_LOCK:
        fork_project._CONFIG_CACHE.clear()
    monkeypatch.setattr(fork_project, '_MAX_CONFIG_CACHE', 2)
    try:
        for i in range(3):
            root = tmp_path / f'fork_{i}'
            root.mkdir()
            (root / 'objdiff.json').write_text(json.dumps({'units': []}), encoding='utf-8')
            fork_project.ForkProject(root)._config_entry()
        with fork_project._CONFIG_LOCK:
            assert len(fork_project._CONFIG_CACHE) == 2
    finally:
        with fork_project._CONFIG_LOCK:
            fork_project._CONFIG_CACHE.clear()

    pc_console._ENTRIES.clear()
    monkeypatch.setattr(pc_console, '_MAX_ENTRIES', 2)
    try:
        for i in range(3):
            root = tmp_path / f'pc_{i}'
            cfg_dir = root / 'config' / 'v1'
            cfg_dir.mkdir(parents=True)
            (cfg_dir / 'functions.json').write_text(json.dumps({'units': {'u': [{'name': f'f{i}'}]}}), encoding='utf-8')
            fp = SimpleNamespace(root=root, manifest={'version': 'v1'})
            assert f'f{i}' in pc_console._entries(fp)
        assert len(pc_console._ENTRIES) == 2
    finally:
        pc_console._ENTRIES.clear()

    assert isinstance(similar_matches._PRIORITIES, OrderedDict)
    assert similar_matches._MAX_PRIORITIES <= 100_000
    assert isinstance(reuse_donors._SHAPES, OrderedDict)
    assert reuse_donors._SHAPES_LIMIT <= 100_000
    assert isinstance(regional._plans, OrderedDict)
    assert regional._MAX_PLANS == 16
    assert store_module.READER_CACHE_KIB == 2 * 1024
    assert store_module.READERS_KEPT == 32
