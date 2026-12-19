"""The project page's assembly diagnostics (status breakdown, libultra report) are built again only when what they read
changes, not at every attempt of a busy project (app/engine/gui.py overview)."""
import json

from decompnet import project
from decompnet.app import function_profile_suggestions, source_assembly
from tests.test_deep_judge_plan import demo  # noqa: F401  (the fixture)


def test_assembly_diagnostics_last_until_a_function_changes(demo, monkeypatch):  # noqa: F811
    net, slug, _ = demo
    calls = []
    real = source_assembly.breakdown
    monkeypatch.setattr(source_assembly, 'breakdown', lambda *a: calls.append(1) or real(*a))
    pid = net._project(slug)['id']
    store = net.project_store(pid)

    def attempt():  # (what every attempt does to the page's other numbers)
        with store.tx() as db:
            db.execute('UPDATE project_totals SET map_revision=map_revision+1 WHERE project_id=?', (pid,))
    first = net.overview(slug)['status_breakdown']
    attempt()
    assert net.overview(slug)['status_breakdown'] == first and len(calls) == 1
    name = store.one("SELECT name FROM functions WHERE project_id=? AND status='open' LIMIT 1", pid)['name']
    with store.tx() as db:
        db.execute("UPDATE functions SET status='asm' WHERE project_id=? AND name=?", (pid, name))
    try:
        attempt()
        assert net.overview(slug)['status_breakdown']['open'] == first['open'] - 1 and len(calls) == 2
    finally:
        with store.tx() as db:
            db.execute("UPDATE functions SET status='open' WHERE project_id=? AND name=?", (pid, name))


def test_a_sync_drops_closed_suggestions_c_once(demo):  # noqa: F811
    net, slug, _ = demo
    pid = net._project(slug)['id']
    bundle = {'function': 'f', 'vram': 1, 'size': 4, 'source': 'int f(void) { return 0; }', 'header': ''}
    cfg = json.loads(net._project(slug)['config'])
    cfg['suggestions'] = [{'id': 1, 'status': 'applied', 'toolchain': 'x', 'function_match': bundle}]
    with net.project_store(pid).tx() as db:  # (written before closed suggestions were compacted)
        db.execute('UPDATE projects SET config=? WHERE id=?', (json.dumps(cfg), pid))
    assert function_profile_suggestions.needs_compact(net.cfg(net._project(slug)))
    net.progress._sync(slug)
    after = net.cfg(net._project(slug))
    assert after['suggestions'][0]['function_match'] == {'function': 'f', 'vram': 1, 'size': 4}


def test_a_settings_hit_is_the_shared_parse():
    text = json.dumps({'a': [1, 2]})
    assert project.settings(text) is project.settings(''.join([text[:3], text[3:]]))
