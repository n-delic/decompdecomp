"""A `switch` without its case labels is never a function's best, and its function is drafted again."""
import pytest

from decompnet.app import deep_permuter
from decompnet.app.lost_labels import lost_labels, retire
from decompnet.network import NetworkError

from .test_overlay_drafts import network  # noqa: F401
from .test_rom import built  # noqa: F401

LOST = 'void f(int v) {\n    switch (v) { /* switch 1; irregular */\n        g(1);\n        break;\n        g(2);\n    }\n}\n'
WHOLE = 'void f(int v) {\n    switch (v) {\n    case 1:\n        g(1);\n        break;\n    default:\n        g(2);\n    }\n}\n'


def test_only_a_switch_with_statements_and_no_label_counts():
    assert lost_labels(LOST)
    assert not lost_labels(WHOLE)
    assert not lost_labels('void f(int v) { switch (v) {} }')
    assert not lost_labels('void f(int v) { switch (v) { block_2: g(v ? 1 : 2); } }')
    assert not lost_labels('/* switch (v) { g(); } */ void f(void) { puts("switch (v) { g(); }"); }')
    assert lost_labels('void f(int v) { switch (g((v))) { h(v ? 1 : 2); } }')


def _best(net, fn):
    return net.store.one('SELECT best_source, best_score, seed_key FROM functions WHERE id=?', fn['id'])


def test_a_wrong_program_is_neither_kept_nor_keeps_a_right_one_out(network):  # noqa: F811
    net, proj, fn = network
    agent = net.attribution_agent('test')
    net._record(fn, agent, 100, LOST, 1)
    assert _best(net, fn)['best_source'] is None
    with net.store.tx() as db:  # saved before this rule
        db.execute('UPDATE functions SET best_source=?, best_score=100 WHERE id=?', (LOST, fn['id']))
    with pytest.raises(NetworkError, match='no case labels'):
        deep_permuter.validate_function(net, proj['slug'], fn['name'])
    net._record(net._function(fn['name'], proj['slug']), agent, 900, WHOLE, 1)
    assert (_best(net, fn)['best_source'], _best(net, fn)['best_score']) == (WHOLE, 900)
    assert not retire(net, proj['id'], fn['id'])


def test_a_saved_lost_best_makes_the_draft_again_and_is_put_aside(network):  # noqa: F811
    net, proj, fn = network
    before = net._draft_plan(net._function(fn['name'], proj['slug']), proj)[0]
    with net.store.tx() as db:
        db.execute("UPDATE functions SET best_source=?, best_score=100, seed_key=? WHERE id=?", (LOST, before, fn['id']))
    marked = net._draft_plan(net._function(fn['name'], proj['slug']), proj)[0]
    assert marked != before
    assert fn["id"] in net.stale_drafts(proj)
    with net.store.tx() as db:
        db.execute('UPDATE functions SET seed_key=? WHERE id=?', (marked, fn['id']))
    assert retire(net, proj['id'], fn['id'])
    row = net._function(fn['name'], proj['slug'])
    assert row['best_source'] is None and row['best_score'] is None
    assert net._draft_plan(row, proj)[0] == marked  # not stale again for having been put aside
