"""Freed memory goes back to the system after the periodic trim, at most once a minute."""
from decompnet import memory_release


def test_release_is_rate_limited_and_never_raises(monkeypatch):
    calls = []
    monkeypatch.setattr(memory_release, '_release', lambda: calls.append(1) or 4096)
    monkeypatch.setattr(memory_release, '_last', float('-inf'))
    assert memory_release.release() == 4096
    assert memory_release.release() == 0  # within the minute
    assert memory_release.release(force=True) == 4096
    assert len(calls) == 2
    monkeypatch.setattr(memory_release, '_release', lambda: 1 / 0)
    assert memory_release.release(force=True) == 0


def test_the_platform_function_runs():
    memory_release._release = None
    assert memory_release.release(force=True) >= 0


def test_project_writers_keep_a_smaller_page_cache(tmp_path):
    from decompnet import store
    catalog = store.Store(tmp_path / 'catalog.db')
    try:
        assert catalog.conn.execute('PRAGMA cache_size').fetchone()[0] == -store.WRITER_CACHE_KIB
    finally:
        catalog.conn.close()
    assert store.PROJECT_WRITER_CACHE_KIB < store.WRITER_CACHE_KIB

