import os
import subprocess
import sys
import time

import pytest

from decompnet.app import deep_memory

pytestmark = pytest.mark.skipif(os.name == "nt", reason="no memory reader on Windows yet")

HOLD = "import sys, time; held = bytearray(b'x') * (300 << 20); print('ready', flush=True); time.sleep(60)"
# a search process with a small parent: the one holding the memory is the one to stop, not the tree's root
PARENT = f"import subprocess, sys; c = subprocess.Popen([sys.executable, '-c', {HOLD!r}]); c.wait(); print(c.returncode, flush=True)"


@pytest.fixture
def parent(monkeypatch):
    monkeypatch.setattr(deep_memory, "_ROOTS", [])
    monkeypatch.setattr(deep_memory.limits, "MEMORY_SNAPSHOT_SECONDS", 0)
    process = subprocess.Popen([sys.executable, "-c", PARENT], stdout=subprocess.PIPE, text=True)
    assert process.stdout.readline().strip() == "ready"
    yield process
    process.kill()
    process.wait()


def test_the_biggest_process_under_a_search_is_stopped(parent, monkeypatch):
    monkeypatch.setattr(deep_memory, "ceiling_bytes", lambda: 150 << 20)
    deep_memory.watch(parent)  # (its thread looks by itself)
    assert parent.stdout.readline().strip() == "-9"
    assert parent.wait(timeout=10) == 0


def test_under_the_ceiling_nothing_is_stopped(parent, monkeypatch):
    monkeypatch.setattr(deep_memory, "ceiling_bytes", lambda: 4 << 30)
    deep_memory.watch(parent)
    time.sleep(deep_memory.CHECK_SECONDS)
    assert deep_memory.check() is None and parent.poll() is None


def test_the_ceiling_is_half_the_memory_unless_set(monkeypatch):
    monkeypatch.setattr(deep_memory.limits, "_total_memory", lambda: 64 << 30)
    monkeypatch.delenv("DECOMP_DEEP_MAX_RAM_PERCENT", raising=False)
    assert deep_memory.ceiling_bytes() == 32 << 30
    for value, expected in (("25", 16 << 30), ("0", 0), ("off", 0), ("junk", 32 << 30), ("500", 32 << 30)):
        monkeypatch.setenv("DECOMP_DEEP_MAX_RAM_PERCENT", value)
        assert deep_memory.ceiling_bytes() == expected, value
