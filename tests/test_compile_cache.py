"""The persistent compiled-object cache: reused across sessions and processes only for the exact same inputs and
compiler, bounded, self-repairing, and never a verdict."""
import json
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path

import pytest

from decompnet import compile_cache, compile_sessions, compile_timing, compiler, toolchains


@pytest.fixture
def builds(tmp_path, monkeypatch):
    """A stand-in compiler in a folder pinned like an installed toolchain, and a project header folder."""
    monkeypatch.setenv('DECOMP_HOME', str(tmp_path / 'home'))
    monkeypatch.setenv('DECOMP_OBJECT_CACHE_MB', '64')
    tool = tmp_path / 'toolchain';tool.mkdir()
    (tool / toolchains.MANIFEST).write_text('{"parts": [{"sha256": "one"}]}')
    program = tool / 'cc';program.write_bytes(b'compiler one')
    include = tmp_path / 'include';include.mkdir()
    (include / 'types.h').write_bytes(b'typedef int T;\n')
    cfg = compiler.CompilerConfig([str(program), '-O2', '-I{include}', '{src}', '-o', '{obj}'], sandbox='none',
                                  identity=('test',), ro_paths=(str(tool),), include_dirs=(str(include),))
    calls = []
    def compile_as(cfg, work, root, source, ext):
        calls.append(source)
        return compiler.CompileResult(True, b'object:' + source.encode(), 'warning: ok', language='c')
    monkeypatch.setattr(compiler, '_compile_as', compile_as)
    compile_cache._sizes.clear();compile_cache._written.clear()  # (each test's store starts unmeasured)
    yield cfg, calls, tool, include
    compile_cache.wait_for_sweeps()


def entries():
    root = compile_cache.directory()
    return sorted(path for path in root.glob('*/*') if not path.name.startswith('.')) if root.exists() else []


def compile_in_session(cfg, header='', source='int entry(){return 1;}'):
    with compile_sessions.session(), compiler.cancellable(lambda: None):
        return compiler.compile_source(cfg, header, source)


def test_a_new_session_reuses_an_object_a_previous_session_stored(builds):
    cfg, calls, _, _ = builds
    before = compile_timing.snapshot()
    first = compile_in_session(cfg)
    second = compile_in_session(cfg)
    after = compile_timing.snapshot()
    assert len(calls) == 1 and len(entries()) == 1
    assert (second.ok, second.obj, second.log, second.language) == (first.ok, first.obj, first.log, first.language)
    assert after.get('object_cache_hits', 0) - before.get('object_cache_hits', 0) == 1
    assert after.get('object_cache_misses', 0) - before.get('object_cache_misses', 0) == 1
    assert after.get('object_cache_stores', 0) - before.get('object_cache_stores', 0) == 1


def test_requests_outside_a_search_reuse_stored_objects_too(builds):
    cfg, calls, _, _ = builds
    first = compiler.compile_source(cfg, '', 'int entry(){return 1;}')
    first.obj = b'caller changed'
    second = compiler.compile_source(cfg, '', 'int entry(){return 1;}')
    assert len(calls) == 1 and second.obj == b'object:int entry(){return 1;}'


def test_every_input_of_the_key_misses_when_it_changes(builds, monkeypatch):
    cfg, calls, tool, include = builds
    compile_in_session(cfg);compile_in_session(cfg)
    assert len(calls) == 1
    compile_in_session(cfg, source='int entry(){return 2;}');assert len(calls) == 2
    compile_in_session(cfg, header='int x;');assert len(calls) == 3
    header = include / 'types.h';stamp = header.stat()
    header.write_bytes(b'typedef long T;\n');os.utime(header, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
    compile_in_session(cfg);assert len(calls) == 4
    compile_in_session(replace(cfg, cmd=[*cfg.cmd, '-g']));assert len(calls) == 5
    monkeypatch.setenv('SYNTHETIC_COMPILER_ENV', 'changed');compile_in_session(cfg);assert len(calls) == 6
    monkeypatch.delenv('SYNTHETIC_COMPILER_ENV')
    # Another compiler with the same size and time stamp: only its content says it differs.
    program = Path(cfg.cmd[0]);stamp = program.stat()
    program.write_bytes(b'compiler two');os.utime(program, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
    compile_in_session(cfg);assert len(calls) == 7
    (tool / toolchains.MANIFEST).write_text('{"parts": [{"sha256": "two"}]}')
    compile_in_session(cfg);assert len(calls) == 8
    compile_in_session(cfg);assert len(calls) == 8


def test_a_corrupt_or_truncated_entry_is_a_miss_and_is_replaced(builds):
    cfg, calls, _, _ = builds
    compile_in_session(cfg)
    [entry] = entries()
    for damage in (lambda data: data[:-3], lambda data: data[:-1] + bytes([data[-1] ^ 1]), lambda data: b''):
        entry.write_bytes(damage(entry.read_bytes()))
        before = compile_timing.snapshot().get('object_cache_corrupt', 0)
        result = compile_in_session(cfg)
        assert result.obj == b'object:int entry(){return 1;}'
        assert compile_timing.snapshot().get('object_cache_corrupt', 0) == before + 1
        assert compile_cache.load(bytes.fromhex(entry.name)).obj == result.obj
    assert len(calls) == 4


def test_the_store_stays_within_its_limit_keeping_the_most_recently_used(builds):
    keys = [bytes([index]) * 32 for index in range(24)]
    for index, key in enumerate(keys):
        compile_cache.store(key, compiler.CompileResult(True, bytes(100_000), ''))
        os.utime(compile_cache._path(key), ns=(index * 10**9, index * 10**9))
    compile_cache.wait_for_sweeps()
    compile_cache.load(keys[0])  # used again: the newest now
    removed = compile_cache.sweep(limit=1024 * 1024)
    sizes = sum(path.stat().st_size for path in entries())
    assert removed > 0 and sizes <= compile_cache.KEEP_FRACTION * 1024 * 1024
    assert compile_cache.load(keys[0]) is not None and compile_cache.load(keys[-1]) is not None
    assert compile_cache.load(keys[1]) is None


def test_a_hit_marks_its_entry_used_only_when_it_was_last_marked_a_while_ago(builds):
    """Touching an entry on every hit made each reuse a file change macOS's fseventsd processes: a deep search
    reusing objects made thousands a minute. A hit within TOUCH_SECONDS of the last mark leaves the file alone."""
    key = bytes([7]) * 32
    compile_cache.store(key, compiler.CompileResult(True, b'object', ''))
    path = compile_cache._path(key)
    recent = time.time_ns() - (compile_cache.TOUCH_SECONDS // 2) * 10**9
    os.utime(path, ns=(recent, recent))
    assert compile_cache.load(key) is not None
    assert path.stat().st_mtime_ns == recent
    old = time.time_ns() - (compile_cache.TOUCH_SECONDS * 2) * 10**9
    os.utime(path, ns=(old, old))
    assert compile_cache.load(key) is not None
    assert path.stat().st_mtime_ns > recent


def test_storing_past_a_fraction_of_the_limit_sweeps_in_the_background(builds, monkeypatch):
    monkeypatch.setenv('DECOMP_OBJECT_CACHE_MB', '1')
    for index in range(40):
        compile_cache.store(index.to_bytes(32, 'big'), compiler.CompileResult(True, bytes(50_000), ''))
    compile_cache.wait_for_sweeps()
    compile_cache.sweep()  # (the last background sweep may have started before the last stores)
    assert sum(path.stat().st_size for path in entries()) <= 1024 * 1024


def test_zero_turns_the_store_off(builds, monkeypatch):
    cfg, calls, _, _ = builds
    monkeypatch.setenv('DECOMP_OBJECT_CACHE_MB', '0')
    compile_in_session(cfg);compile_in_session(cfg)
    assert len(calls) == 2 and not compile_cache.directory().exists()


@pytest.mark.parametrize('change', ['program on PATH', 'unpinned folder', 'linux-vm'])
def test_compilers_it_cannot_fingerprint_compile_every_session(builds, tmp_path, change):
    cfg, calls, tool, _ = builds
    if change == 'program on PATH':
        cfg = replace(cfg, cmd=['cc', *cfg.cmd[1:]])
    elif change == 'unpinned folder':
        (tool / toolchains.MANIFEST).unlink()
    else:
        cfg = replace(cfg, linux_vm=True)
        assert compile_cache.key(cfg, b'key', 'linux-vm', b'') is None
        return
    compile_in_session(cfg);compile_in_session(cfg)
    assert len(calls) == 2 and not entries()


def test_failures_cancelled_compiles_and_artifact_captures_store_nothing(builds, monkeypatch):
    cfg, calls, _, _ = builds
    with compiler.capture_artifacts(lambda work: None):
        compiler.compile_source(cfg, '', 'int entry(){return 1;}')
    assert not entries()
    def cancel():
        if calls:raise RuntimeError('cancelled')
    with compile_sessions.session(), pytest.raises(RuntimeError, match='cancelled'), compiler.cancellable(cancel):
        compiler.compile_source(cfg, '', 'int entry(){return 1;}')
    assert not entries()
    monkeypatch.setattr(compiler, '_compile_as', lambda *a: compiler.CompileResult(False, None, 'timeout'))
    compile_in_session(cfg)
    assert not entries()


def test_concurrent_writers_leave_only_whole_entries(builds):
    results = {index: compiler.CompileResult(True, bytes([index]) * 5000, f'log {index}') for index in range(8)}
    def write(index):
        compile_cache.store(bytes([index % 8]) * 32, results[index % 8])
        return compile_cache.load(bytes([index % 8]) * 32)
    with ThreadPoolExecutor(8) as pool:
        loaded = list(pool.map(write, range(64)))
    assert all(result is not None and result.obj == results[index % 8].obj for index, result in enumerate(loaded))
    script = ('import sys\nfrom decompnet import compile_cache, compiler\n'
              'for index in range(40):\n'
              '    compile_cache.store(bytes([index % 4 + 100]) * 32, compiler.CompileResult(True, bytes([index % 4]) * 9000, ""))\n'
              '    assert compile_cache.load(bytes([index % 4 + 100]) * 32).obj == bytes([index % 4]) * 9000\n')
    processes = [subprocess.Popen([sys.executable, '-c', script], env=dict(os.environ)) for _ in range(4)]
    assert all(process.wait(60) == 0 for process in processes)
    assert len(entries()) == 12
    assert not [path for path in compile_cache.directory().glob('*/.*.tmp')]


def test_donor_declaration_errors_are_reused_only_for_the_same_inputs(builds, monkeypatch):
    cfg, calls, tool, include = builds
    diagnostic = "cfe: Error: include/context.h, line 2: redeclaration of 'label'; previous declaration at line 1"
    def compile_as(cfg, work, root, source, ext):
        calls.append(source)
        return compiler.CompileResult(False, None, diagnostic)
    monkeypatch.setattr(compiler, '_compile_as', compile_as)

    with compiler.donor_declaration_cache():
        assert not compile_in_session(cfg).ok
        assert compile_in_session(cfg).log == diagnostic
        assert len(calls) == 1
        compile_in_session(cfg, header='extern int label;')
        assert len(calls) == 2
        (include / 'types.h').write_text('typedef short T;\n')
        compile_in_session(cfg)
        assert len(calls) == 3
        (tool / 'cc').write_bytes(b'new compiler')
        compile_in_session(cfg)
        assert len(calls) == 4
    assert not compile_in_session(cfg).ok and len(calls) == 5


@pytest.mark.parametrize('failure', [
    'compiler timed out after 12s',
    "cfe: Error: func.c, line 7: redefinition of 'x'\nCompiler or build process exceeded memory limit",
])
def test_donor_rejection_cache_does_not_store_resource_failures(builds, monkeypatch, failure):
    cfg, calls, _, _ = builds
    def compile_as(cfg, work, root, source, ext):
        calls.append(source)
        return compiler.CompileResult(False, None, failure)
    monkeypatch.setattr(compiler, '_compile_as', compile_as)
    with compiler.donor_declaration_cache():
        assert compile_in_session(cfg).log == failure
        assert compile_in_session(cfg).log == failure
    assert len(calls) == 2 and not entries()


def test_donor_cache_keeps_a_fresh_cpp_fallback_after_a_c_error(builds, monkeypatch):
    cfg, calls, _, _ = builds
    diagnostic = "cfe: Error: func.c, line 3: redeclaration of 'item'"

    def compile_as(cfg, work, root, source, ext):
        calls.append(ext)
        if calls == ['c', 'cpp', 'c', 'cpp']:
            return compiler.CompileResult(True, b'valid C++ object', '', language='c++')
        return compiler.CompileResult(False, None, diagnostic)

    monkeypatch.setattr(compiler, '_compile_as', compile_as)
    with compiler.donor_declaration_cache():
        assert not compile_in_session(replace(cfg, cplusplus=True)).ok
        assert compile_in_session(replace(cfg, cplusplus=True)).ok
    assert calls == ['c', 'cpp', 'c', 'cpp']


def test_a_store_within_its_limit_is_not_scanned_again_until_a_limits_worth_is_written(builds, monkeypatch):
    """A sweep stats every entry (675,000 files in a busy home, ~5 s of the app's processor). Once one has measured the
    store, writes that cannot take it over the limit start no other, until a whole limit's worth was written."""
    monkeypatch.setenv('DECOMP_OBJECT_CACHE_MB', '1')
    scans = []
    real = compile_cache._remove_oldest
    monkeypatch.setattr(compile_cache, '_remove_oldest', lambda root, limit: scans.append(1) or real(root, limit))
    compile_cache.store(bytes(32), compiler.CompileResult(True, bytes(10_000), ''))
    compile_cache.wait_for_sweeps()
    assert scans == [1]  # (this process's first store)
    for index in range(1, 40):  # ~400 KB: more than 1/16 of the limit, still within it
        compile_cache.store(index.to_bytes(32, 'big'), compiler.CompileResult(True, bytes(10_000), ''))
    compile_cache.wait_for_sweeps()
    assert scans == [1]
    for index in range(40, 120):  # past the limit: swept back within it
        compile_cache.store(index.to_bytes(32, 'big'), compiler.CompileResult(True, bytes(10_000), ''))
    compile_cache.wait_for_sweeps()
    compile_cache.sweep()
    assert len(scans) >= 2 and sum(path.stat().st_size for path in entries()) <= 1024 * 1024


def test_a_new_process_counts_from_the_last_sweep_instead_of_scanning(builds, monkeypatch):
    """A worker process's first store scanned the whole store (708,000 entries in a busy home): a recent sweep's count,
    left beside the store, is trusted instead."""
    monkeypatch.setenv('DECOMP_OBJECT_CACHE_MB', '1')
    compile_cache.store(bytes(32), compiler.CompileResult(True, bytes(10_000), ''))
    compile_cache.wait_for_sweeps()
    assert (compile_cache.directory() / compile_cache.SWEEP_STATE).exists()
    compile_cache._sizes.clear();compile_cache._written.clear()  # (another process: nothing measured yet)
    scans = []
    real = compile_cache._remove_oldest
    monkeypatch.setattr(compile_cache, '_remove_oldest', lambda root, limit: scans.append(1) or real(root, limit))
    compile_cache.store((1).to_bytes(32, 'big'), compiler.CompileResult(True, bytes(10_000), ''))
    compile_cache.wait_for_sweeps()
    assert scans == []
    # an old count is not trusted
    state = compile_cache.directory() / compile_cache.SWEEP_STATE
    state.write_text(json.dumps({'total': 0, 'at': time.time() - compile_cache.STATE_SECONDS - 1}))
    compile_cache._sizes.clear();compile_cache._written.clear()
    compile_cache.store((2).to_bytes(32, 'big'), compiler.CompileResult(True, bytes(10_000), ''))
    compile_cache.wait_for_sweeps()
    assert scans == [1]
