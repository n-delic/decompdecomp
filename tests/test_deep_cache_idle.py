"""app/deep_cache.py ends a cache child nobody has used for a while, so a sweep over every project's cache doesn't
leave one idle `decomp-mcp-gateway deep-cache` process per project for the rest of the app's life (60 of them were
found under one app). A fake child stands in for the gateway, so this runs without a Rust build."""
import json
import sys
import textwrap

import pytest

from decompnet.app import deep_cache, mcp_gateway


class Store:
    def __init__(self, path):
        self.path = path


@pytest.fixture
def fake_child(tmp_path, monkeypatch):
    log = tmp_path / 'requests.jsonl'
    script = tmp_path / 'fake_gateway.py'
    script.write_text(textwrap.dedent(f"""\
        import json, sys
        for line in sys.stdin:
            request = json.loads(line)
            with open({str(log)!r}, 'a') as out:
                out.write(line)
            answer = {{'ok': True, 'rows': {{}}, 'misses': [], 'trials': 0, 'payloads': 0, 'bytes': 0}}
            print(json.dumps(answer), flush=True)
        """))
    exe = tmp_path / 'fake-gateway'
    exe.write_text(f'#!/bin/sh\nshift 3\nexec {sys.executable} {script}\n')
    exe.chmod(0o755)
    monkeypatch.setattr(mcp_gateway, 'program', lambda: exe)
    monkeypatch.setattr(deep_cache, '_caches', {})
    yield log
    deep_cache._close_all()


def requests(log):
    return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []


def test_an_idle_child_is_ended_after_its_writes_and_a_later_request_starts_it_again(fake_child, tmp_path):
    cache = deep_cache.for_store(Store(tmp_path / '1.sqlite3'))
    cache.get(1, ['deep-v1:' + 'a' * 64])
    first = cache.process
    assert first is not None and first.poll() is None
    cache.record(1, 'deep-v1:' + 'b' * 64, 'miss', 'r', 'f')  # buffered, not yet sent

    assert deep_cache.close_idle(idle=3600) == 0  # in use recently: kept
    assert cache.process is first

    assert deep_cache.close_idle(idle=0) == 1
    assert cache.process is None and first.poll() is not None
    assert [r['op'] for r in requests(fake_child)] == ['get', 'put']  # the buffered write went out before the end
    assert cache.pending(1, 'deep-v1:' + 'b' * 64) is None

    cache.get(1, ['deep-v1:' + 'c' * 64])
    assert cache.process is not None and cache.process is not first and cache.process.poll() is None


def test_one_sweep_ends_every_idle_projects_child(fake_child, tmp_path):
    caches = [deep_cache.for_store(Store(tmp_path / f'{n}.sqlite3')) for n in range(5)]
    for cache in caches:
        cache.misses(1)
    assert all(c.process is not None for c in caches)
    assert deep_cache.close_idle(idle=0) == 5
    assert all(c.process is None for c in caches)


def test_a_cache_busy_in_another_thread_is_left_for_the_next_sweep(fake_child, tmp_path):
    cache = deep_cache.for_store(Store(tmp_path / '1.sqlite3'))
    cache.misses(1)
    import threading
    held, release = threading.Event(), threading.Event()

    def hold():
        with cache.lock:
            held.set()
            release.wait(5)

    thread = threading.Thread(target=hold)
    thread.start()
    held.wait(5)
    try:
        assert deep_cache.close_idle(idle=0) == 0
        assert cache.process is not None
    finally:
        release.set()
        thread.join()
    assert deep_cache.close_idle(idle=0) == 1
