import os
import threading
import time

from decompnet.app.forkengine import _CrossProcessLock


def test_background_yields_to_foreground_waiter(tmp_path):
    lock_path = tmp_path / "build"
    bg = _CrossProcessLock(lock_path)
    bg._is_background = staticmethod(lambda: True)

    sentinel = tmp_path / "build.fg.1234.5678.wait"
    sentinel.write_bytes(b"")
    acquired = []

    def worker():
        with bg.hold():
            acquired.append(time.monotonic())

    t0 = time.monotonic()
    th = threading.Thread(target=worker)
    th.start()
    time.sleep(0.35)
    assert acquired == []
    sentinel.unlink()
    th.join(timeout=3.0)
    assert len(acquired) == 1
    assert acquired[0] - t0 >= 0.30


def test_stale_sentinel_ignored_and_cleaned(tmp_path):
    lock_path = tmp_path / "build"
    bg = _CrossProcessLock(lock_path)
    bg._is_background = staticmethod(lambda: True)

    stale = tmp_path / "build.fg.9999.1.wait"
    stale.write_bytes(b"")
    old = time.time() - 120.0
    os.utime(stale, (old, old))

    with bg.hold():
        pass
    assert not stale.exists()


def test_foreground_cleans_sentinel_on_acquire(tmp_path):
    lock_path = tmp_path / "build"
    fg = _CrossProcessLock(lock_path)
    fg._is_background = staticmethod(lambda: False)
    with fg.hold():
        assert list(tmp_path.glob("*.wait")) == []
    assert list(tmp_path.glob("*.wait")) == []
