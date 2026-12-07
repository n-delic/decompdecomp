"""A project's symbol table is built once, however many deep turns ask for it at the same moment."""
import threading
import time
from types import SimpleNamespace

from decompnet.app.engine.core import Core


def test_turns_starting_together_build_the_table_once():
    reads = []

    def rows(sql, project_id):
        reads.append(project_id)
        time.sleep(.05)  # (long enough for every thread to arrive while the first one reads)
        return [{"name": "f", "address": 0x80000000, "size": 4, "kind": "func", "fn": 1}]

    engine = SimpleNamespace(_judged_symbols=threading.local(), _sym_override={}, _syms={})
    engine.project_store = lambda _: SimpleNamespace(all=rows)
    engine._build_symbols = lambda project_id: Core._build_symbols(engine, project_id)
    tables = []
    threads = [threading.Thread(target=lambda: tables.append(Core.symbols(engine, 1))) for _ in range(30)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert reads == [1]
    assert len(tables) == 30 and all(table is tables[0] for table in tables)
    assert tables[0].by_name["f"].address == 0x80000000


def test_a_lane_follows_renames_made_in_the_app():
    """The lane's engine wraps `symbols` as the permuter worker's does, so a rename in the app reaches its judge."""
    from decompnet.app import deep_lanes
    source = open(deep_lanes.__file__, encoding='utf-8').read()
    assert 'follow_symbol_edits(net)' in source.split('def child(', 1)[1].split('net.deep_sweeps', 1)[0]
