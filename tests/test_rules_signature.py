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
    (tmp_path / 'a.json').write_text('{}')   # a new file changes the folder's modification time
    os.utime(tmp_path, ns=(time.time_ns(), time.time_ns() + 10**9))
    assert any(path.endswith('a.json') for path, *_ in rules.signature())
    assert len(calls) == 2
    monkeypatch.setattr(rules_signature, 'REFRESH', 0.0)   # an in-place edit: seen once the time runs out
    rules.signature()
    assert len(calls) == 3
