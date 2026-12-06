"""The app's garbage collector is tuned so a big heap doesn't stall every thread (app/gc_tuning.py)."""
import gc
import logging

import pytest

from decompnet.app import gc_tuning


@pytest.fixture
def restore_gc():
    thresholds, callbacks = gc.get_threshold(), list(gc.callbacks)
    yield
    gc.set_threshold(*thresholds)
    gc.callbacks[:] = callbacks
    gc.unfreeze()


def test_install_raises_thresholds_and_freeze_moves_the_heap(restore_gc):
    assert gc_tuning.install(logging.getLogger('test'), freeze_after=-1)
    assert gc.get_threshold() == gc_tuning.THRESHOLDS
    gc_tuning.freeze(logging.getLogger('test'))
    assert gc.get_freeze_count() > 0


def test_can_be_switched_off(monkeypatch, restore_gc):
    monkeypatch.setenv('DECOMP_GC', '0')
    before = gc.get_threshold()
    assert not gc_tuning.install(logging.getLogger('test'), freeze_after=-1)
    assert gc.get_threshold() == before


def test_slow_collections_are_logged(monkeypatch, restore_gc, caplog):
    monkeypatch.setattr(gc_tuning, 'SLOW_MS', 0.0)
    log = logging.getLogger('test-gc')
    gc_tuning.install(log, freeze_after=-1)
    with caplog.at_level(logging.INFO, logger='test-gc'):
        gc.collect()
    assert any('slow garbage collection' in r.message for r in caplog.records)
