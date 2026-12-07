"""decompnet.repairs: the one door to the repair library, on its Python backend (the default) and its Rust backend.

The Rust tests need the pure-Rust library (libdecomprepair_core, built from repair_library.toml's pin by `uv sync` or the app,
or named by DECOMP_REPAIR_LIB) and skip without it; CI has no Rust build of it yet. Each backend is chosen when a process
starts, so the Rust checks run in a child process."""
import json
import os
import subprocess
import sys
import textwrap

import pytest

from decompnet.repairs import _library, _wire

SOURCE = "s32 f(s32 a, s32 b) {\n    s32 t;\n    t = a + b;\n    if (t > 3) {\n        return t;\n    }\n    return a;\n}\n"


def _child(code, backend, **env):
    full = dict(os.environ, DECOMP_REPAIR_BACKEND=backend, **env)
    done = subprocess.run([sys.executable, '-c', textwrap.dedent(code)], env=full, capture_output=True, text=True, timeout=300)
    assert done.returncode == 0, done.stderr[-3000:]
    return json.loads(done.stdout.strip().splitlines()[-1])


def test_wire_escapes_every_separator_inside_text():
    text = 'a,b[c](d)={e}\\f\tg\nh'
    assert _wire.encode(text) == 'u:a\\Cb\\Lc\\R\\Pd\\Q\\E\\Be\\D\\\\f\\Tg\\Nh'
    assert _wire.encode([1, True, None, ('x', b'\x01')]) == '[1,1,none,[u:x,[1]]]'
    assert _wire.encode({'k': 2}) == '[[u:k,2]]' and _wire.encode({'b', 'a'}) == '[u:a,u:b]'
    with pytest.raises(_wire.Unencodable):
        _wire.encode(1.5)
    with pytest.raises(_wire.Unencodable):
        _wire.encode(object())


def test_answers_restore_tuples_and_frozen_values_restore_their_types():
    assert _wire.answer(b'[{"t":["fam","src"]},{"t":[]}]') == [('fam', 'src'), ()]
    assert _wire.untag({'tuple': [{'frozenset': ['a']}, {'set': [1]}, {'dict': [['k', {'list': [1]}]]}]}) == (frozenset({'a'}), {1}, {'k': [1]})
    assert _wire.untag({'pattern': 'a+', 'flags': 2}).flags & 2


def test_python_backend_is_the_installed_package_itself():
    found = _child("""
        import json
        import decomprepair.csource
        from decompnet.repairs import csource
        import decompnet.repairs.call_lifetime_repairs as by_import
        import decomprepair.call_lifetime_repairs
        print(json.dumps([csource is decomprepair.csource, by_import is decomprepair.call_lifetime_repairs]))
    """, 'python')
    assert found == [True, True]


def test_an_unknown_backend_is_refused():
    done = subprocess.run([sys.executable, '-c', 'import decompnet.repairs'], env=dict(os.environ, DECOMP_REPAIR_BACKEND='fortran'),
                          capture_output=True, text=True, timeout=120)
    assert done.returncode != 0 and 'DECOMP_REPAIR_BACKEND' in done.stderr


def test_a_missing_library_says_how_to_get_one(monkeypatch):
    monkeypatch.setattr(_library, 'candidates', lambda: [('nowhere', _library.Path('/nonexistent/lib'))])
    _library.reset_for_tests()
    with pytest.raises(_library.LibraryMissing, match='uv sync'):
        _library.load()
    _library.reset_for_tests()


rust = pytest.mark.skipif(_library.library_path() is None, reason='the Rust repair library is not built here')


@rust
def test_rust_backend_answers_like_the_python_package():
    found = _child(f"""
        import json
        from decompnet.repairs import csource, branch_layout_repairs
        source = {SOURCE!r}
        print(json.dumps([list(csource.find(source, 'f')), branch_layout_repairs.variants(source, 'f'),
                          csource.find.__module__, type(csource.find(source, 'f')).__name__]))
    """, 'rust')
    import decomprepair.branch_layout_repairs
    import decomprepair.csource
    assert found[0] == list(decomprepair.csource.find(SOURCE, 'f'))
    assert found[1] == [list(item) for item in decomprepair.branch_layout_repairs.variants(SOURCE, 'f')]
    assert found[2] == 'decompnet.repairs.csource' and found[3] == 'tuple'


@rust
def test_rust_backend_refuses_loudly_what_it_has_no_twin_for():
    found = _child("""
        import json
        from decompnet.repairs import _rust, call_lifetime_repairs, target_edge_repairs
        out = []
        for function in (call_lifetime_repairs.block_path, target_edge_repairs.variants):
            try:
                function('x', 1)
            except _rust.NoRustTwin as error:
                out.append(str(error))
        try:
            call_lifetime_repairs.not_a_function
        except AttributeError as error:
            out.append(str(error))
        print(json.dumps(out))
    """, 'rust')
    assert 'no Rust twin' in found[0] and 'another shape' in found[1] and 'known to the Rust backend' in found[2]


@rust
def test_rust_backend_keeps_generators_patches_and_the_registry_working():
    found = _child(f"""
        import json, sys, inspect
        from decompnet.repairs import mips_references, registry
        import decompnet.repairs.csource as csource
        gen = mips_references.references(bytes(8), 0, 8, 0x80000000)
        patched = []
        original = csource.find
        csource.find = lambda *a: (1, 2)
        import decompnet.repairs
        patched.append(list(decompnet.repairs.csource.find('', '')))
        csource.find = original
        repairs = registry.all()
        first = next(r for r in repairs if r.runs_in('draft') and not r.rule)
        module = sys.modules[first.function().__module__]
        print(json.dumps([inspect.isgenerator(gen) or hasattr(gen, '__next__'), patched, bool(getattr(module, 'FAMILIES', ())),
                          registry.run(first.module, source={SOURCE!r}, name='f', header='', arch='mips', asm='', flags=()) is not None]))
    """, 'rust')
    assert found == [True, [[1, 2]], True, True]
