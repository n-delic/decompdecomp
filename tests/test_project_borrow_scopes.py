"""Overlapping borrowing() scopes end in any order (an error report: the reuse cascade failed with
"list.remove(x): x not in list" when another thread's scope ended first)."""
import threading

from decompnet.project_files import Files


def files():
    f = Files.__new__(Files)
    f.lock = threading.RLock()
    f._scopes = []
    f.opened = {}
    f.borrows = {}
    return f


def test_overlapping_scopes_end_in_any_order():
    f = files()
    first, second = f.borrowing(), f.borrowing()
    first.__enter__()
    second.__enter__()
    first_scope, second_scope = f._scopes
    second.__exit__(None, None, None)  # its set equals the first's (both empty): list.remove took the first's
    assert f._scopes == [first_scope] and f._scopes[0] is first_scope
    for scope in f._scopes:
        scope.add(7)  # a project opened while the first scope's work runs (project_files' open)
    first.__exit__(None, None, None)
    assert f._scopes == []
    assert second_scope == set()
