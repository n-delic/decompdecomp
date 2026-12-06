"""The checked Rust twins: routed twins answer from Rust, others only after a cut-off, a changed Python file never does."""
import json
import sys
import types

import pytest

from decompnet.app import rust_twins


class Core:
    def __init__(self, answer):
        self.answer, self.calls = answer, []

    def call(self, name, *args):
        self.calls.append((name, args))
        return self.answer


@pytest.fixture
def module(tmp_path, monkeypatch):
    path = tmp_path / 'twin_probe.py'
    path.write_text('x = 1\n')
    mod = types.ModuleType('decomprepair.twin_probe')
    mod.__file__ = str(path)
    mod.variants = lambda source, name, header='': [('python', source)]
    monkeypatch.setitem(sys.modules, 'decomprepair.twin_probe', mod)
    monkeypatch.setattr(rust_twins, '_installed', set())
    monkeypatch.setattr(rust_twins, '_rescued', set())
    return mod, path


def use(monkeypatch, tmp_path, path, route, core):
    import hashlib
    table = tmp_path / 'twins.json'
    table.write_text(json.dumps({'twins': {'twin_probe': {'sha256': hashlib.sha256(path.read_bytes()).hexdigest(), 'route': route}}}))
    monkeypatch.setattr(rust_twins, 'TABLE', table)
    rust_twins._table.cache_clear()
    monkeypatch.setattr(rust_twins, '_core', lambda: core)
    yield_ = rust_twins.install()
    rust_twins._table.cache_clear()
    return yield_


def test_routed_twin_answers_from_rust_with_defaults(module, monkeypatch, tmp_path):
    mod, path = module
    core = Core([('rust', 'c')])
    assert use(monkeypatch, tmp_path, path, True, core) == 1
    assert mod.variants('c', 'f') == [('rust', 'c')]
    assert core.calls == [('twin_probe.variants', ('c', 'f', ''))]


def test_rust_declining_falls_back_to_python(module, monkeypatch, tmp_path):
    mod, path = module
    use(monkeypatch, tmp_path, path, True, Core(NotImplemented))
    assert mod.variants('c', 'f') == [('python', 'c')]


def test_unrouted_twin_waits_for_a_cut_off(module, monkeypatch, tmp_path):
    mod, path = module
    core = Core([('rust', 'c')])
    use(monkeypatch, tmp_path, path, False, core)
    rust_twins._table.cache_clear()
    monkeypatch.setattr(rust_twins, '_table', lambda: {'twin_probe': {}})
    assert mod.variants('c', 'f') == [('python', 'c')] and not core.calls
    assert rust_twins.rescue('decomprepair.twin_probe')
    assert mod.variants('c', 'f') == [('rust', 'c')]


def test_a_changed_python_file_is_not_routed(module, monkeypatch, tmp_path):
    mod, path = module
    core = Core([('rust', 'c')])
    import hashlib
    table = tmp_path / 'twins.json'
    table.write_text(json.dumps({'twins': {'twin_probe': {'sha256': hashlib.sha256(b'old').hexdigest(), 'route': True}}}))
    monkeypatch.setattr(rust_twins, 'TABLE', table)
    rust_twins._table.cache_clear()
    monkeypatch.setattr(rust_twins, '_core', lambda: core)
    assert rust_twins.install() == 0
    rust_twins._table.cache_clear()
    assert mod.variants('c', 'f') == [('python', 'c')]


def test_the_shipped_table_names_installed_modules():
    table = json.loads(rust_twins.TABLE.read_text())['twins']
    assert len(table) > 100 and all(set(v) == {'sha256', 'route'} for v in table.values())


def test_the_shipped_table_routes_every_twin_whatever_its_speed():
    # a twin is listed only because its Rust equalled its Python on every recorded call; speed no longer decides
    table = json.loads(rust_twins.TABLE.read_text())['twins']
    assert all(v['route'] is True for v in table.values())


def test_the_verifier_routes_by_equality_only():
    import pathlib
    source = (pathlib.Path(__file__).resolve().parent.parent / 'tools' / 'verify_rust_twins.py').read_text()
    assert 'route=True' in source and '--slower' not in source


def test_a_prefetched_answer_is_used_for_exactly_the_same_call(module, monkeypatch, tmp_path):
    pytest.importorskip('decomprepair._rust_core')
    mod, path = module
    core = Core([('single', 'c')])
    use(monkeypatch, tmp_path, path, True, core)
    rust_twins._prefetched.answers = {('twin_probe', rust_twins._encode(('c', 'f', ''))): [('batched', 'c')]}
    try:
        assert mod.variants('c', 'f') == [('batched', 'c')] and not core.calls
        assert mod.variants('d', 'f') == [('single', 'c')]   # another source: asked alone
    finally:
        rust_twins.forget()


def test_dispatch_many_answers_are_split_by_length():
    assert rust_twins._split(b'2\nni5\n[a,b]0\n') == ['ni', '[a,b]', '']
    assert rust_twins._split(b'') == []


def test_prefetch_without_the_batch_entry_point_changes_nothing(monkeypatch):
    monkeypatch.setattr(rust_twins, '_many', lambda: None)
    assert rust_twins.prefetch(source='c', name='f') == 0
    assert rust_twins._ready('twin_probe', ('c', 'f', '')) is NotImplemented


def test_keyword_only_parameters_travel_in_signature_order(module, monkeypatch, tmp_path):
    # preheader_order_repairs and kin declare `language` and `int_bits` after `*`; the library reads them by position
    mod, path = module
    mod.variants = lambda source, name, header='', *, language=None, int_bits=None: [('python', source)]
    core = Core([('rust', 'c')])
    assert use(monkeypatch, tmp_path, path, True, core) == 1
    assert mod.variants('c', 'f', int_bits=32) == [('rust', 'c')]
    assert core.calls == [('twin_probe.variants', ('c', 'f', '', None, 32))]
