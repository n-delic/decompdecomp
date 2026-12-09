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
    assert store_module.MMAP_SIZE_BYTES == 64 * 1024 * 1024


def test_read_cache_byte_budget_ttl_pruning_and_clear_idle():
    import time as time_mod

    from decompnet.read_cache import ReadCache

    rc = ReadCache(max_entries=10, max_bytes=2000)
    # Two ~800-byte strings fit under 2000 bytes
    assert rc.get('a', 1, lambda: 'x' * 800) == 'x' * 800
    assert rc.get('b', 1, lambda: 'y' * 800) == 'y' * 800
    assert list(rc.entries.keys()) == ['a', 'b']

    # Touch 'a' so 'b' is LRU, then insert 'c' (~800 bytes) -> evicts 'b'
    assert rc.get('a', 1, lambda: 'should-not-run') == 'x' * 800
    assert rc.get('c', 1, lambda: 'z' * 800) == 'z' * 800
    assert 'b' not in rc.entries
    assert set(rc.entries.keys()) == {'a', 'c'}
    assert rc.stats()['entries'] == 2
    assert rc.stats()['bytes'] > 0

    # Expired TTL entries are pruned on trim
    rc.get('ephemeral', 1, lambda: 'short', ttl=0.01)
    time_mod.sleep(0.02)
    rc.get('d', 1, lambda: 'w')
    assert 'ephemeral' not in rc.entries

    # clear_idle drops all non-in-flight entries and resets bytes
    dropped = rc.clear_idle()
    assert dropped == len(rc.entries) + dropped
    assert len(rc.entries) == 0
    assert rc.total_bytes == 0


def test_store_trim_idle_and_files_lru_trim(tmp_path, monkeypatch):
    from decompnet import project_files
    from decompnet.store import Store

    s1 = Store(tmp_path / 'one.sqlite3')
    s2 = Store(tmp_path / 'two.sqlite3')
    s3 = Store(tmp_path / 'three.sqlite3')
    try:
        for st in (s1, s2, s3):
            st.one('SELECT 1')
            st.read_cache.get('k', 1, lambda: 'v' * 256)
            assert len(st._readers) >= 1
            assert len(st.read_cache.entries) == 1

        files = object.__new__(project_files.Files)
        import threading
        files.lock = threading.RLock()
        files.opened = OrderedDict([(1, s1), (2, s2), (3, s3)])
        files.removed = set()
        files.slugs = {'p1': 1, 'p2': 2, 'p3': 3}

        trimmed = files.trim_idle(keep=2)
        assert trimmed == 1
        # s1 (oldest) had its idle readers and read_cache trimmed; s2 and s3 stay warm
        assert len(s1._readers) == 0
        assert len(s1.read_cache.entries) == 0
        assert len(s2._readers) >= 1
        assert len(s3._readers) >= 1
    finally:
        for st in (s1, s2, s3):
            st.close_readers()
            st.conn.close()


def test_jobs_evicts_oldest_finished_keeps_running(monkeypatch):
    import threading

    from decompnet.app import support

    monkeypatch.setattr(support, 'MAX_FINISHED_JOBS', 2)
    jobs = support.Jobs()
    gate = threading.Event()
    running_id = jobs.start('long', lambda log: gate.wait(5))
    done_ids = []
    for i in range(4):
        jid = jobs.start(f'short-{i}', lambda log, n=i: n)
        done_ids.append(jid)
        # Wait briefly for quick thread completion
        for _ in range(200):
            if jobs.jobs.get(jid, {}).get('state') == 'done':
                break
            import time as time_mod
            time_mod.sleep(0.005)
    try:
        assert running_id in jobs.jobs
        assert jobs.jobs[running_id]['state'] == 'running'
        finished_kept = [jid for jid, j in jobs.jobs.items() if j['state'] != 'running']
        assert len(finished_kept) <= 2
        assert done_ids[-1] in jobs.jobs
        assert done_ids[0] not in jobs.jobs
        assert done_ids[0] not in jobs.cancel_events
    finally:
        gate.set()


def test_progress_baselines_and_signatures_lru(tmp_path, monkeypatch):
    from decompnet.app import progress

    monkeypatch.setattr(progress, 'MAX_BASELINES', 2)
    monkeypatch.setattr(progress, 'MAX_SIGNATURES', 2)
    net = network_module.Network(tmp_path / 'prog.db')
    try:
        prog = progress.Progress(net)
        for i in range(4):
            prog._keep_baseline(i, None)
            prog._keep_signature(f'proj-{i}', (i,))
        assert list(prog.baselines.keys()) == [2, 3]
        assert list(prog.signatures.keys()) == ['proj-2', 'proj-3']
    finally:
        net.store.close_readers()
        net.store.conn.close()


def test_view_snapshots_maps_and_agent_outcomes_and_weak_locks_and_gc(tmp_path, monkeypatch):
    import gc

    from decompnet.app import agent_tokens, gc_tuning, view_snapshots

    # GC gen2 threshold is tighter than (50_000, 20, 50)
    assert gc_tuning.THRESHOLDS[1] <= 10
    assert gc_tuning.THRESHOLDS[2] <= 10

    # ViewSnapshots.maps cap
    assert view_snapshots.MAX_MAPS == 8
    snaps = view_snapshots.Snapshots()
    assert isinstance(snaps.maps, OrderedDict)

    # agent_tokens._agent_outcomes cap
    monkeypatch.setattr(agent_tokens, 'MAX_AGENT_OUTCOMES', 3)
    dummy = SimpleNamespace()
    for i in range(5):
        agent_tokens._keep_outcome(dummy, (1, i), {'score': i})
    assert list(dummy._agent_outcomes.keys()) == [(1, 2), (1, 3), (1, 4)]

    # Network weak lock maps reclaim unreferenced locks
    net = network_module.Network(tmp_path / 'locks.db')
    try:
        lock = network_module._WeakRLock()
        net._attempt_locks[(1, 100)] = lock
        assert (1, 100) in net._attempt_locks
        del lock
        gc.collect()
        assert (1, 100) not in net._attempt_locks
    finally:
        net.store.close_readers()
        net.store.conn.close()


def test_memory_diagnostics_helper_and_endpoint(tmp_path):
    from starlette.testclient import TestClient

    from decompnet.app import memory_diagnostics, server
    from decompnet.app.engine import RomNetwork

    net = RomNetwork(tmp_path / 'diag.db', tmp_path)
    try:
        report = memory_diagnostics.memory_diagnostics(net)
        assert report['rss_bytes'] > 0
        assert report['rss_mb'] > 0
        assert len(report['gc']['counts']) == 3
        assert len(report['gc']['thresholds']) == 3
        assert 'core' in report['caches']
        assert 'stores' in report['caches']
        assert 'progress' in report['caches']
        assert 'network' in report['caches']
        assert 'forkengine' in report['caches']
        assert report['elapsed_ms'] < 500

        mcp, manager, _sec, _quit = server.build(net, tmp_path, 0, 'secret-token', headless=True)
        try:
            client = TestClient(mcp.streamable_http_app(), base_url='http://127.0.0.1:0')
            # Unauthenticated request is rejected
            unauth = client.get('/api/debug/memory', headers={'host': '127.0.0.1:0'})
            assert unauth.status_code == 401
            # Authenticated window request succeeds
            from decompnet.app import window
            resp = client.get('/api/debug/memory', headers={
                'host': '127.0.0.1:0',
                'user-agent': window.TOKEN_AGENT + 'secret-token',
            })
            assert resp.status_code == 200
            data = resp.json()
            assert data['rss_bytes'] > 0
            assert 'jobs' in data['caches']
            assert 'agents' in data['caches']
        finally:
            if getattr(net, 'autosave', None):
                net.autosave.close()
            if getattr(net, 'hosted_sync', None):
                net.hosted_sync.stop()
            if getattr(net, 'startup', None):
                net.startup.close()
            if getattr(net, 'attempt_workers', None):
                net.attempt_workers.close()
            if getattr(net, 'permuter', None):
                net.permuter.close()
            if getattr(net, 'local_verifiers', None):
                net.local_verifiers.close()
            manager.shutdown()
    finally:
        net.store.close_readers()
        net.store.conn.close()
