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


def test_the_table_reads_only_the_symbols_and_keeps_every_name(tmp_path):
    """Overlays load different functions at one address: each name resolves, and the address keeps the name read
    last. The build used to look every symbol up among the functions as well, which added nothing."""
    from decompnet.store import Store

    store = Store(tmp_path / 'a.db')
    with store.tx() as db:
        db.execute("INSERT INTO projects(id,slug,root,config) VALUES(1,'p','/','{}')")
        db.executemany("INSERT INTO symbols(project_id,name,address,size,kind) VALUES(1,?,?,?,?)", [
            ('late_data', 0x80200000, 16, 'data'), ('func_overlay_a', 0x80100000, 8, 'func'),
            ('func_overlay_b', 0x80100000, 8, 'func'), ('boot', 0x80000400, 32, 'func')])
        db.execute("INSERT INTO functions(project_id,name,vram,size) VALUES(1,'func_overlay_a',?,8)", (0x80100000,))
        db.execute("INSERT INTO symbols(project_id,name,address) VALUES(2,'another_game',1)")
    asked = []
    real = store.all
    store.all = lambda sql, *args: asked.append(sql) or real(sql, *args)
    engine = SimpleNamespace(_judged_symbols=threading.local(), _sym_override={}, _syms={}, project_store=lambda _: store)
    table = Core._build_symbols(engine, 1)
    assert len(asked) == 1 and 'functions' not in asked[0]
    assert list(table.by_name) == ['boot', 'func_overlay_a', 'func_overlay_b', 'late_data']  # in address order
    assert table.resolve('func_overlay_a') == table.resolve('func_overlay_b') == 0x80100000
    assert table.name_at(0x80100000) == ('func_overlay_b', 0) and table.label(0x80200004) == 'late_data+0x4'
    assert table.starts == [0x80000400, 0x80100000, 0x80200000]
