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
    assert pruned == 10
    remaining = {r['id'] for r in net.store.all("SELECT id FROM agents")}
    assert canonical_id in remaining
    assert other_id in remaining
    assert len(remaining) == 3


def test_prune_never_lets_a_new_agent_reuse_a_pruned_id(tmp_path):
    # Project databases keep attempts under agent ids; a reused id credits them to a new helper's card.
    net = Network(tmp_path / 'catalog.db')
    with sqlite3.connect(net.store.path) as db:
        db.execute("INSERT INTO agents(name,owner,token_hash) VALUES('claude-1','www','tok-o')")
        top = max(db.execute("INSERT INTO agents(name,owner,token_hash) VALUES(?,?,?)",
                             (f'www.permuter-{i}', 'www', f'tok-{i}')).lastrowid for i in range(5))
    database_cleanup.prune_permuter_agents(net)
    with sqlite3.connect(net.store.path) as db:
        fresh = db.execute("INSERT INTO agents(name,owner,token_hash) VALUES('opencode-1','www','tok-n')").lastrowid
    assert fresh > top
