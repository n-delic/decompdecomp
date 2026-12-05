"""Tests for file metadata-keyed caching in candidate_scope.digest()."""

from __future__ import annotations

import hashlib
import os

import pytest

from decompnet import candidate_scope


@pytest.mark.skipif(os.name != 'posix', reason='Windows hashes directly')
def test_digest_caches_unchanged_file_and_invalidates_on_change(tmp_path, monkeypatch):
    target = tmp_path / "header.h"
    target.write_text("int x;\n", encoding="utf-8")

    reads = []
    real_open = type(target).open

    def counting_open(self, *args, **kwargs):
        if self == target and args == ('rb',):
            reads.append(self)
        return real_open(self, *args, **kwargs)

    monkeypatch.setattr(type(target), "open", counting_open)

    d1 = candidate_scope.digest(target)
    d2 = candidate_scope.digest(target)
    assert d1 == hashlib.sha256(b"int x;\n").hexdigest()
    assert d2 == d1
    assert len(reads) == 1

    target.write_text("int x; int y;\n", encoding="utf-8")
    d3 = candidate_scope.digest(target)
    assert d3 == hashlib.sha256(b"int x; int y;\n").hexdigest()
    assert d3 != d1
    assert len(reads) == 2


def test_digest_returns_unavailable_for_missing_file(tmp_path):
    assert candidate_scope.digest(tmp_path / "missing.h") == "unavailable"


def test_edit_with_restored_mtime_changes_digest(tmp_path):
    target = tmp_path / 'header.h'
    target.write_bytes(b'int x;')
    before = target.stat()
    original = candidate_scope.digest(target)
    target.write_bytes(b'int y;')
    os.utime(target, ns=(before.st_atime_ns, before.st_mtime_ns))
    assert candidate_scope.digest(target) != original


def test_atomic_replacement_with_same_mtime_changes_digest(tmp_path):
    target, replacement = tmp_path / 'header.h', tmp_path / 'replacement.h'
    target.write_bytes(b'int x;')
    before = target.stat()
    original = candidate_scope.digest(target)
    replacement.write_bytes(b'int y;')
    os.utime(replacement, ns=(before.st_atime_ns, before.st_mtime_ns))
    replacement.replace(target)
    assert candidate_scope.digest(target) != original
