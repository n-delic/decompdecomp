"""Opening a project waited behind another game's symbol table being built: one lock guarded every project's table,
cached reads included, and cross-game reuse rebuilds tables all the time (it visits more games than the cache keeps)."""

import threading
from collections import OrderedDict

from decompnet.app.engine.core import Core


class _Store:
    def __init__(self, gate=None):
        self.gate, self.reads = gate, 0

    def all(self, sql, project_id):
        self.reads += 1
        if self.gate is not None:
            self.gate.wait(5)
        return [{'name': f'func_{project_id}', 'address': 0x80000400, 'size': 8, 'kind': 'func', 'fn': 1}]


class _Engine:
    symbols = Core.symbols
    _build_symbols = Core._build_symbols

    def __init__(self, stores):
        self._judged_symbols = threading.local()
        self._sym_override = {}
        self._syms = OrderedDict()
        self.stores = stores

    def project_store(self, project_id):
        return self.stores[project_id]


def test_a_cached_table_is_read_while_another_project_builds():
    gate = threading.Event()
    net = _Engine({1: _Store(gate), 2: _Store()})
    assert net.symbols(2).by_name['func_2']
    slow = threading.Thread(target=net.symbols, args=(1,))
    slow.start()
    try:
        answered = []
        reader = threading.Thread(target=lambda: answered.append(net.symbols(2)))
        reader.start()
        reader.join(2)
        assert answered, "project 2's cached table waited for project 1's build"
    finally:
        gate.set()
        slow.join(5)
    assert net.symbols(1).by_name['func_1']


def test_one_build_per_project_however_many_ask():
    gate = threading.Event()
    store = _Store(gate)
    net = _Engine({1: store})
    tables = []
    threads = [threading.Thread(target=lambda: tables.append(net.symbols(1))) for _ in range(8)]
    for thread in threads:
        thread.start()
    gate.set()
    for thread in threads:
        thread.join(5)
    assert store.reads == 1 and len({id(t) for t in tables}) == 1
