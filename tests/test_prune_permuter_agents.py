import sqlite3

from decompnet.app import database_cleanup
from decompnet.network import Network


def test_prune_permuter_agents_removes_legacy_rows_and_keeps_canonical_and_others(tmp_path):
    net = Network(tmp_path / 'catalog.db')
    with sqlite3.connect(net.store.path) as db:
        canonical_id = db.execute(
            "INSERT INTO agents(name,owner,token_hash) VALUES('www.permuter','www','tok-c')"
        ).lastrowid
        other_id = db.execute(
            "INSERT INTO agents(name,owner,token_hash) VALUES('claude-1','www','tok-o')"
        ).lastrowid
        for i in range(10):
            db.execute(
                "INSERT INTO agents(name,owner,token_hash) VALUES(?,?,?)",
                (f'www.permuter-{1000 + i}', 'www', f'tok-{i}'),
            )
        db.execute(
            "INSERT INTO agents(name,owner,token_hash) VALUES(?,?,?)",
            ('permuter-9999', 'www', 'tok-bare'),
        )
    pruned = database_cleanup.prune_permuter_agents(net)
    assert pruned == 11
    remaining = {r['id'] for r in net.store.all("SELECT id FROM agents")}
    assert canonical_id in remaining
    assert other_id in remaining
    assert len(remaining) == 2
