import os
from pathlib import Path

import pytest

from decompnet.app.progress import _read
from decompnet.app.progress_file_cache import FileCache
from decompnet.network import NetworkError


def test_cached_read_only_reads_changed_files_and_detects_restored_mtime(tmp_path,monkeypatch):
    (tmp_path/'src').mkdir()
    first=tmp_path/'src/a.c';second=tmp_path/'src/b.c'
    first.write_text('int a;');second.write_text('int b;')
    cache=FileCache()
    original=Path.read_text;reads=[]
    def read(path,*args,**kwargs):
        reads.append(path.name)
        return original(path,*args,**kwargs)
    monkeypatch.setattr(Path,'read_text',read)
    assert _read(tmp_path,cache=cache)=={'src/a.c':'int a;','src/b.c':'int b;'}
    reads.clear()
    before=first.stat()
    first.write_text('int c;');os.utime(first,ns=(before.st_atime_ns,before.st_mtime_ns))
    assert _read(tmp_path,cache=cache)['src/a.c']=='int c;'
    assert reads==['a.c']
    second.unlink()
    assert 'src/b.c' not in _read(tmp_path,cache=cache)
    first.unlink();first.symlink_to(tmp_path/'elsewhere')
    with pytest.raises(NetworkError,match='symbolic link'):_read(tmp_path,cache=cache)


def test_saved_file_scan_keeps_only_progress_inputs_and_checks_their_types(tmp_path):
    (tmp_path/'src').mkdir()
    (tmp_path/'src/.local.c').write_text('int local;')
    (tmp_path/'src/next.c.tmp').write_text('======= temporary output')
    (tmp_path/'other.c').write_text('int other;')
    (tmp_path/'src/nested').mkdir()
    (tmp_path/'src/nested/other.c').write_text('int nested;')
    assert _read(tmp_path) == {'src/.local.c': 'int local;'}

    (tmp_path/'src/conflict.c').mkdir()
    with pytest.raises(NetworkError, match="Progress path 'src/conflict.c' is not a regular file"):
        _read(tmp_path)


def test_file_cache_memory_is_bounded_and_conflicts_not_cached(tmp_path):
    path=tmp_path/'decompdecomp.json';path.write_text('=======')
    cache=FileCache(limit=10)
    with pytest.raises(NetworkError,match='conflicts'):_read(tmp_path,cache=cache)
    assert not cache.files
    for i in range(10):
        path=tmp_path/str(i);path.write_text('123456')
        cache.put(path,path.stat(),'123456')
    assert cache.bytes<=10 and len(cache.files)==1


def test_over_budget_scan_retains_hits_instead_of_evicting_the_entire_working_set(tmp_path,monkeypatch):
    (tmp_path/'src').mkdir()
    expected={f'src/{name}.c':'123456' for name in ('a','b','c')}
    for name,text in expected.items():(tmp_path/name).write_text(text)
    cache=FileCache(limit=12)
    original=Path.read_text;reads=[]
    def read(path,*args,**kwargs):
        reads.append(path.name)
        return original(path,*args,**kwargs)
    monkeypatch.setattr(Path,'read_text',read)
    assert _read(tmp_path,cache=cache)==expected
    for _ in range(3):
        reads.clear()
        assert _read(tmp_path,cache=cache)==expected
        assert len(reads)==1  # Old LRU policy rereads all three files every pass.
        assert cache.bytes<=12
    # A different project can replace the prior scan's entries; they aren't pinned forever.
    other=tmp_path/'other';(other/'src').mkdir(parents=True)
    (other/'src/new.c').write_text('654321')
    assert _read(other,cache=cache)=={'src/new.c':'654321'}
    reads.clear()
    assert _read(other,cache=cache)=={'src/new.c':'654321'}
    assert reads==[] and cache.bytes<=12


def test_concurrent_scans_keep_project_text_and_budget_separate(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    folders=[]
    for label in ('one','two'):
        folder=tmp_path/label;(folder/'src').mkdir(parents=True)
        for i in range(4):(folder/'src'/f'f{i}.c').write_text(label*3)
        folders.append((folder,{f'src/f{i}.c':label*3 for i in range(4)}))
    cache=FileCache(limit=24)
    def scan(item):
        folder,expected=item
        for _ in range(5):assert _read(folder,cache=cache)==expected
    with ThreadPoolExecutor(2) as pool:list(pool.map(scan,folders))
    assert cache.bytes==sum(len(text.encode()) for text in cache.files.values())<=24


def test_signature_consistency_and_immediate_change_detection(tmp_path):
    from decompnet.app.progress import Progress
    (tmp_path / 'src').mkdir()
    (tmp_path / 'best').mkdir()
    (tmp_path / 'include').mkdir()
    a = tmp_path / 'src/a.c'
    a.write_text('int a(void) { return 1; }\n', encoding='utf-8')
    (tmp_path / 'include/common.h').write_text('typedef int s32;\n', encoding='utf-8')

    sig1 = Progress._signature(tmp_path)
    sig2 = Progress._signature(tmp_path)
    assert sig1 == sig2

    # Same-size overwrite within the same millisecond must immediately change _signature.
    a.write_text('int a(void) { return 2; }\n', encoding='utf-8')
    sig3 = Progress._signature(tmp_path)
    assert sig3 != sig2

    # Adding a file immediately changes _signature.
    b = tmp_path / 'best/b.c'
    b.write_text('int b(void) { return 0; }\n', encoding='utf-8')
    sig4 = Progress._signature(tmp_path)
    assert sig4 != sig3

    # Deleting a file immediately changes _signature.
    b.unlink()
    sig5 = Progress._signature(tmp_path)
    assert sig5 != sig4
    assert 'best/b.c' not in {entry[0] for entry in sig5}


def test_stat_hash_cache_matches_cold_scan_and_enforces_racy_clean_guard(tmp_path, monkeypatch):
    from decompnet.app import progress, saves

    (tmp_path / 'src').mkdir()
    (tmp_path / 'include').mkdir()
    src_a = tmp_path / 'src/a.c'
    src_a.write_text('int a(void) { return 1; }\n', encoding='utf-8')
    (tmp_path / 'include/common.h').write_text('typedef int s32;\n', encoding='utf-8')
    manifest = {
        'format': 2, 'saved_at': 1700000000, 'revision': 1,
        'game': {'sha1': 'demo'}, 'headers': {'': 'common.h'},
        'layout': [{'name': 'a', 'vram': 0x1000, 'size': 4, 'status': 'open'}],
        'functions': {'a': {'vram': 0x1000, 'matched_by': 'agent', 'readable': False}},
        'notes': [{'function': 'a', 'text': 'hi', 'by': 'agent'}],
        'verification': {},
    }
    for name, text in saves.split_manifest_dict(manifest).items():
        (tmp_path / name).write_text(text, encoding='utf-8')

    # Within the 1-second racy-clean window: must NOT trust stat cache; same-size overwrite
    # within the same millisecond (even with restored mtime) must be detected immediately.
    hcache = progress.StatHashCache()
    h_racy1 = progress._snapshot_hashes(tmp_path, hash_cache=hcache)
    assert h_racy1 == progress._Snapshot.of(progress._read(tmp_path)).files
    assert len(hcache) == 0  # racy files are not admitted to the stat cache

    before = src_a.stat()
    src_a.write_text('int a(void) { return 2; }\n', encoding='utf-8')
    os.utime(src_a, ns=(before.st_atime_ns, before.st_mtime_ns))
    h_racy2 = progress._snapshot_hashes(tmp_path, hash_cache=hcache)
    assert h_racy2['src/a.c'] != h_racy1['src/a.c']
    assert h_racy2 == progress._Snapshot.of(progress._read(tmp_path)).files

    # Once files are older than the racy-clean window (simulate via racy_ns=0 for speed after
    # testing racy_ns=1s above), warm scan must match cold scan with zero file reads.
    aged_cache = progress.StatHashCache(racy_ns=0)
    cold = progress._snapshot_hashes(tmp_path, hash_cache=aged_cache)
    assert cold == progress._Snapshot.of(progress._read(tmp_path)).files
    assert len(aged_cache) == 2  # src/a.c and include/common.h

    reads = []
    original_read_text = Path.read_text

    def tracking_read(self, *args, **kwargs):
        reads.append(self.name)
        return original_read_text(self, *args, **kwargs)

    monkeypatch.setattr(Path, 'read_text', tracking_read)
    warm = progress._snapshot_hashes(tmp_path, hash_cache=aged_cache)
    assert warm == cold
    assert reads == []

    # Modifying a file, adding a file, or deleting a file immediately changes hashes.
    src_a.write_text('int a(void) { return 3; }\n', encoding='utf-8')
    after_mod = progress._snapshot_hashes(tmp_path, hash_cache=aged_cache)
    assert after_mod['src/a.c'] != warm['src/a.c']
    assert reads == ['a.c']

    reads.clear()
    src_b = tmp_path / 'src/b.c'
    src_b.write_text('int b(void) { return 4; }\n', encoding='utf-8')
    after_add = progress._snapshot_hashes(tmp_path, hash_cache=aged_cache)
    assert 'src/b.c' in after_add and reads == ['b.c']

    src_b.unlink()
    after_del = progress._snapshot_hashes(tmp_path, hash_cache=aged_cache)
    assert 'src/b.c' not in after_del


def test_stat_hash_cache_stays_bounded_under_lru_limit(tmp_path):
    from decompnet.app.progress import StatHashCache

    hcache = StatHashCache(limit=5, racy_ns=0)
    for i in range(12):
        p = tmp_path / f'f{i}.c'
        p.write_text(f'int f{i}(void) {{ return {i}; }}\n', encoding='utf-8')
        assert hcache.put(p, p.stat(), f'hash{i}') is True
    assert len(hcache) == 5
    # Oldest entries (0..6) were evicted; newest (7..11) remain.
    for i in range(7):
        p = tmp_path / f'f{i}.c'
        assert hcache.get(p, p.stat()) is None
    for i in range(7, 12):
        p = tmp_path / f'f{i}.c'
        assert hcache.get(p, p.stat()) == f'hash{i}'


def test_split_manifest_cache_and_split_manifest_dict():
    from decompnet.app import saves

    manifest = {
        'format': 2, 'saved_at': 1700000000, 'revision': 7,
        'game': {'sha1': 'abc'}, 'headers': {'': 'common.h'},
        'layout': [{'name': 'f0', 'vram': 0x1000, 'size': 8, 'status': 'open'}],
        'functions': {'f0': {'vram': 0x1000, 'matched_by': 'agent', 'readable': False}},
        'notes': [{'function': 'f0', 'text': 'note', 'by': 'agent'}],
        'verification': {'f0': {'compiler': 'ido-7.1'}},
    }
    joined = saves.manifest_text(manifest)
    from_text = saves.split_manifest(joined)
    from_dict = saves.split_manifest_dict(manifest)
    assert from_dict == from_text
    # Mutating caller's dict must not poison the cached split.
    from_text[saves.MANIFEST] = 'mutated'
    assert saves.split_manifest(joined) == from_dict
