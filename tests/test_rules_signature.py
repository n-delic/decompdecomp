"""The cheaper rules.signature: one folder scan per unchanged folder, a new or replaced file seen at once."""
import os
import time

import pytest

rules = pytest.importorskip('decomprepair.rules')
from decompnet.app import rules_signature  # noqa: E402


def test_scans_once_and_sees_changes(tmp_path, monkeypatch):
    monkeypatch.setenv(rules.ENVIRONMENT, str(tmp_path))
    rules_signature.clear()
    assert rules.signature is rules_signature.signature
    calls = []
    original = rules_signature._original
    monkeypatch.setattr(rules_signature, '_original', lambda: calls.append(1) or original())
    first = rules.signature()
    for _ in range(100):
        assert rules.signature() == first
    assert len(calls) == 1
    monkeypatch.setattr(rules_signature, 'CHECK', 0.0)   # (another process's new file is seen within CHECK seconds)
    (tmp_path / 'a.json').write_text('{}')   # a new file changes the folder's modification time
    os.utime(tmp_path, ns=(time.time_ns(), time.time_ns() + 10**9))
    assert any(path.endswith('a.json') for path, *_ in rules.signature())
    assert len(calls) == 2
    monkeypatch.setattr(rules_signature, 'REFRESH', 0.0)   # an in-place edit: seen once the time runs out
    rules.signature()
    assert len(calls) == 3


def test_calls_within_check_seconds_touch_no_folder(tmp_path, monkeypatch):
    """About 30 proposal workers ask all the time: between looks, the answer comes from memory, with no stat."""
    monkeypatch.setenv(rules.ENVIRONMENT, str(tmp_path))
    rules_signature.clear()
    looks = []
    key = rules_signature._key
    monkeypatch.setattr(rules_signature, '_key', lambda: looks.append(1) or key())
    first = rules.signature()
    for _ in range(1000):
        assert rules.signature() == first
    assert len(looks) == 1
    rules_signature.clear()   # add_repair_rule clears it in the process that wrote the rule: seen at once
    (tmp_path / 'b.json').write_text('{}')
    assert any(path.endswith('b.json') for path, *_ in rules.signature())
