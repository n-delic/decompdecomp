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
    assert len(table) > 100 and all({'sha256', 'route'} <= set(v) <= {'sha256', 'route', 'evidence'} for v in table.values())
    assert {v.get('evidence', 'sample') for v in table.values()} <= {'sample', 'corpus'}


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


def verifier():
    import importlib.util
    import pathlib
    path = pathlib.Path(__file__).resolve().parent.parent / 'tools' / 'verify_rust_twins.py'
    spec = importlib.util.spec_from_file_location('verify_rust_twins_tool', path)
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    return tool


def test_the_verifier_decodes_the_corpus_into_the_pythons_argument_shapes():
    tool = verifier()
    hexed = lambda text: '.'.join(f'{ord(c):x}' for c in text)   # noqa: E731
    rows = tool._rows(f'[[20,{hexed("nop")},{hexed("nop")}],[6f,{hexed("a")},-]]')
    assert rows == [(' ', 'nop', 'nop'), ('o', 'a', '')] and all(isinstance(row, tuple) for row in rows)   # tuples: `('o', ...) in rows`
    assert tool._table(f'[[{hexed("owner")},4096]]') == [['owner', 4096]] and tool._table('none') is None
    assert tool._atom('none', 'x', None) is None and tool._atom('1', 'big_endian', False) is True
    assert tool._atom('-', 'header', '') == '' and tool._atom('12', 'limit', None) == 12


def test_the_verifier_calls_the_python_with_keyword_only_parameters_and_a_resolver_over_the_table():
    import inspect
    tool = verifier()

    def variants(source, name, rows, *, header='', resolve=None):
        return [(header, resolve('owner') if resolve else None, source)]
    signature = inspect.signature(variants)
    assert tool.python_call(variants, signature, ['c', 'f', [], 'h', [['owner', 7]]]) == [('h', 7, 'c')]
    assert tool.python_call(variants, signature, ['c', 'f', [], 'h', None]) == [('h', None, 'c')]


def test_the_verifier_mutants_are_seeded_and_edit_one_argument():
    import inspect
    import random
    tool = verifier()
    signature = inspect.signature(lambda source, name, rows: None)
    args = ['int f(void)\n{\n    s32 a = 4;\n    return a + 1;\n}\n', 'f', [('r', 'nop', 'nop'), ('r', 'sll', 'sll')]]
    first = list(tool.mutants(args, signature, 12, random.Random('x')))
    assert first == list(tool.mutants(args, signature, 12, random.Random('x')))
    assert first and all(m[1] == 'f' and (m[0] != args[0] or len(m[2]) == 1) for m in first)
    assert args[2] == [('r', 'nop', 'nop'), ('r', 'sll', 'sll')]   # the recorded call is never edited in place
