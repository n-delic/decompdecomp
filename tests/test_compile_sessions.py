"""Search-local caches preserve input identity, cancellation, artifacts and private staging."""
import os
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

import pytest

from decompnet import compile_sessions, compiler


@pytest.fixture
def builds(tmp_path, monkeypatch):
    monkeypatch.setenv('DECOMP_HOME', str(tmp_path / 'scratch'))
    monkeypatch.setattr(compile_sessions, 'RECHECK_SECONDS', 0)  # (these tests edit headers between two compiles)
    include = tmp_path / 'include';include.mkdir()
    (include / 'types.h').write_bytes(b'typedef int T;\r\n')
    cfg = compiler.CompilerConfig(['fake-cc'], sandbox='none', identity=('test',), include_dirs=(str(include),))
    calls = []
    def compile_as(cfg, work, root, source, ext):
        calls.append((work, source, cfg.cmd))
        assert (work / 'include' / 'types.h').read_bytes().endswith(b'\n')
        return compiler.CompileResult(True, source.encode(), 'ok')
    monkeypatch.setattr(compiler, '_compile_as', compile_as)
    return cfg, calls, include


def test_prepared_session_reuses_headers_and_successful_objects_but_not_results_across_runs(builds):
    cfg, calls, _ = builds
    with compile_sessions.session(), compiler.cancellable(lambda: None):
        first = compiler.compile_source(cfg, 'int x;', 'int entry(){return 1;}')
        first.log = 'caller changed'
        second = compiler.compile_source(cfg, 'int x;', 'int entry(){return 1;}')
        assert second.log == 'ok' and len(calls) == 1
        work = calls[0][0]
        marker = (work / 'include' / 'types.h').stat().st_mtime_ns
        compiler.compile_source(cfg, 'int x;', 'int entry(){return 2;}')
        assert calls[-1][0] == work and (work / 'include' / 'types.h').stat().st_mtime_ns == marker
    assert not work.exists()
    with compile_sessions.session():compiler.compile_source(cfg, 'int x;', 'int entry(){return 1;}')
    assert len(calls) == 3


def test_cache_invalidates_exact_header_bytes_flags_environment_and_tool(builds, monkeypatch, tmp_path):
    cfg, calls, include = builds
    executable = tmp_path / 'compiler';executable.write_bytes(b'one')
    cfg = replace(cfg, cmd=[str(executable)])
    with compile_sessions.session():
        def run(config=cfg, header='int x;'):
            compiler.compile_source(config, header, 'int entry(){return 1;}')
        run();run();assert len(calls) == 1
        path = include / 'types.h';stamp = path.stat()
        path.write_bytes(b'typedef long T;\n')
        os.utime(path, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
        run();assert len(calls) == 2
        run(header='long x;');assert len(calls) == 3
        run(replace(cfg, cmd=[str(executable), '-O2']));assert len(calls) == 4
        monkeypatch.setenv('SYNTHETIC_COMPILER_ENV', 'changed');run();assert len(calls) == 5
        executable.write_bytes(b'different executable');run();assert len(calls) == 6


def test_session_resets_outputs_restores_headers_and_handles_removed_includes(builds):
    cfg, calls, include = builds
    with compile_sessions.session():
        compiler.compile_source(cfg, '', 'int entry(){return 1;}')
        work = calls[0][0]
        (work / 'include' / 'types.h').write_text('compiler changed this')
        (work / 'include' / 'unexpected.h').write_text('stale')
        (work / 'stale.o').write_bytes(b'old')
        compiler.compile_source(cfg, '', 'int entry(){return 2;}')
        assert (work / 'include' / 'types.h').read_bytes() == b'typedef int T;\n'
        assert not (work / 'stale.o').exists() and not (work / 'include' / 'unexpected.h').exists()
        (include / 'types.h').unlink()
        # Observe staging directly since the test compiler expects types.h.
        compile_sessions.current().prepare(cfg, '')
        assert not (work / 'include' / 'types.h').exists()


def test_cancelled_cache_hit_raises_without_running_or_poisoning_cache(builds):
    cfg, calls, _ = builds
    def cancel():raise RuntimeError('cancelled')
    with compile_sessions.session():
        compiler.compile_source(cfg, '', 'int entry(){return 1;}')
        with pytest.raises(RuntimeError, match='cancelled'), compiler.cancellable(cancel):
            compiler.compile_source(cfg, '', 'int entry(){return 1;}')
        compiler.compile_source(cfg, '', 'int entry(){return 1;}')
        assert len(calls) == 1


@pytest.mark.parametrize('macro', ['__TIME__', '__DATE__', '__TIMESTAMP__', '__FILE__', '__BASE_FILE__'])
def test_volatile_or_path_dependent_inputs_do_not_reuse_objects(builds, macro):
    cfg, calls, _ = builds
    with compile_sessions.session():
        for _ in range(2):compiler.compile_source(cfg, '', f'int entry(){{return {macro}[0];}}')
    assert len(calls) == 2


def test_failures_artifact_capture_and_untrusted_code_never_short_circuit(builds, monkeypatch):
    cfg, calls, _ = builds
    with compile_sessions.session():
        for _ in range(2):
            with compiler.capture_artifacts(lambda work: calls.append(('artifact', work))):
                compiler.compile_source(cfg, '', 'int entry(){return 1;}')
        assert len(calls) == 4 and calls[0][0] != calls[2][0]
        for _ in range(2):assert not compiler.compile_source(cfg, '', 'asm("bad");').ok
        monkeypatch.setattr(compiler, '_compile_as', lambda *a: compiler.CompileResult(False, None, 'timeout'))
        for _ in range(2):compiler.compile_source(cfg, '', 'int entry(){return 1;}')
        assert not compile_sessions.current().results


def test_cache_bound_and_thread_ownership(builds):
    cfg, calls, _ = builds
    with compile_sessions.session() as session:
        with compile_sessions.session() as nested:assert nested is session
        for i in range(140):compiler.compile_source(cfg, '', f'int entry(){{return {i};}}')
        assert len(session.results) == 128 and session.bytes <= 32 * 1024 * 1024
        with ThreadPoolExecutor(2) as pool:
            def work(_):
                assert compile_sessions.current() is None
                with compile_sessions.session() as child:
                    assert child.owner == threading.get_ident() and child is not session
                    compiler.compile_source(cfg, '', 'int entry(){return 1;}')
            list(pool.map(work, range(2)))
        assert calls[-1][0] != calls[-2][0]


@pytest.mark.parametrize('value,expected', [('1',1), ('4',4), ('1000',256), ('bad',None), ('0',None), ('-1',None)])
def test_concurrency_override_is_bounded(monkeypatch,value,expected):
    monkeypatch.setenv('DECOMP_COMPILER_THREADS', value)
    assert compiler.concurrency_limit() == (expected or max(2, (os.cpu_count() or 4)-1))


@pytest.mark.parametrize('source', ['#define JOIN(a,b) a##b\nint entry(){return JOIN(__TI,ME__)[0];}',
                                    'int entry(){return __TI\\\nME__[0];}'])
def test_indirect_volatile_macros_cannot_enter_cache(builds, source):
    cfg, calls, _ = builds
    with compile_sessions.session():
        for _ in range(2):compiler.compile_source(cfg, '', source)
    assert len(calls) == 2


def test_session_cleanup_on_failure_and_byte_budget(builds, monkeypatch):
    cfg, calls, _ = builds
    work = None
    with pytest.raises(RuntimeError, match='synthetic failure'):
        with compile_sessions.session() as session:
            compiler.compile_source(cfg, '', 'int entry(){return 1;}')
            work = calls[0][0]
            payload = compiler.CompileResult(True, bytes(2 * 1024 * 1024), '')
            for i in range(20):session.put(str(i), payload)
            assert len(session.results) == 16 and session.bytes == 32 * 1024 * 1024
            monkeypatch.setattr(compiler, '_compile_as', lambda *a: (_ for _ in ()).throw(RuntimeError('synthetic failure')))
            compiler.compile_source(cfg, '', 'int entry(){return 2;}')
    assert work is not None and not work.exists() and compile_sessions.current() is None


def test_cpp_result_keeps_language_and_caller_settings_private(builds, monkeypatch):
    cfg, calls, _ = builds
    cfg = replace(cfg, cplusplus=True)
    def compile_as(cfg, work, root, source, ext):
        calls.append(ext)
        return compiler.CompileResult(ext == 'cpp', b'object' if ext == 'cpp' else None, '', language='c++' if ext == 'cpp' else 'c')
    monkeypatch.setattr(compiler, '_compile_as', compile_as)
    with compile_sessions.session():
        first = compiler.compile_source(cfg, '', 'int entry(){return 1;}')
        first.effective_settings = {'caller':'changed'}
        second = compiler.compile_source(cfg, '', 'int entry(){return 1;}')
        assert first.language == second.language == 'c++'
        assert second.effective_settings is None and calls == ['c', 'cpp']


def test_directory_symlinks_use_ordinary_staging_and_missing_roots_still_fail(builds, tmp_path):
    cfg, calls, include = builds
    other = tmp_path / 'other';other.mkdir();(other / 'nested.h').write_text('int nested;')
    try:(include / 'link').symlink_to(other, target_is_directory=True)
    except (OSError, NotImplementedError):pytest.skip('directory symlinks unavailable')
    with compile_sessions.session():
        compiler.compile_source(cfg, '', 'int entry(){return 1;}')
        assert not compile_sessions.current().results and len(calls) == 1
        assert 'session' not in calls[0][0].name
        with pytest.raises(FileNotFoundError):
            compiler.compile_source(replace(cfg, include_dirs=(str(tmp_path / 'absent'),)), '', 'int entry(){return 1;}')


@pytest.mark.parametrize('header', ['#include "/external/header.h"', '#include <external.h>',
                                   '#define H "external.h"\n#include H', '%:include "/external/header.h"',
                                   '#include_next "types.h"', '#import "/external/header.h"',
                                   '#/**/include "/external/header.h"', '#/**/include MISSING_HEADER'])
def test_uncaptured_includes_cannot_reuse_objects(builds, header):
    cfg, calls, _ = builds
    with compile_sessions.session():
        for _ in range(2):compiler.compile_source(cfg, header, 'int entry(){return 1;}')
    assert len(calls) == 2


def test_captured_literal_include_remains_cacheable(builds):
    cfg, calls, _ = builds
    with compile_sessions.session():
        for _ in range(2):compiler.compile_source(cfg, '#include "types.h"', 'int entry(){return 1;}')
    assert len(calls) == 1


@pytest.mark.parametrize('args', [['-I/external'], ['-I', '/external'], ['-include', '/external.h'],
                                 ['-Wp,-include,/external.h'], ['@/external.rsp']])
def test_external_command_include_inputs_bypass_object_cache(builds, args):
    cfg, calls, _ = builds
    cfg = replace(cfg, cmd=[*cfg.cmd, *args])
    with compile_sessions.session():
        for _ in range(2):compiler.compile_source(cfg, '', 'int entry(){return 1;}')
    assert len(calls) == 2


def test_headers_are_trusted_for_the_recheck_window_then_read_again(builds, monkeypatch):
    cfg, calls, include = builds
    monkeypatch.setattr(compile_sessions, 'RECHECK_SECONDS', 60)
    clock = [100.]
    monkeypatch.setattr(compile_sessions.time, 'monotonic', lambda: clock[0])
    reads = []
    from decompnet import compile_headers
    real = compile_headers.read
    monkeypatch.setattr(compile_headers, 'read', lambda roots: reads.append(roots) or real(roots))
    staged = []
    real_stage = compile_headers.stage
    monkeypatch.setattr(compile_headers, 'stage', lambda *args: staged.append(1) or real_stage(*args))
    def run(source):
        compiler.compile_source(cfg, 'int x;', source)
    with compile_sessions.session():
        for index in range(5):run(f'int entry(){{return {index};}}')
        assert len(reads) == 1 and len(staged) == 1 and len(calls) == 5
        (include / 'types.h').write_bytes(b'typedef long T;\n')
        run('int entry(){return 9;}')  # still inside the window: the earlier bytes
        assert len(reads) == 1
        clock[0] += 61
        run('int entry(){return 10;}')
        assert len(reads) == 2 and len(staged) == 2
        assert (calls[-1][0] / 'include' / 'types.h').read_bytes() == b'typedef long T;\n'
        run('int entry(){return 11;}')
        assert len(reads) == 2 and len(staged) == 2


def test_parallel_batches_reuse_staged_headers_and_refresh_changed_inputs(builds, monkeypatch):
    from pathlib import Path

    from decompnet import candidate_runner
    from decompnet.app import mcp_gateway

    cfg, _, include = builds
    monkeypatch.setattr(mcp_gateway, 'program', lambda: 'gateway')
    headers = []
    def run(jobs, **_):
        inc = Path(jobs[0].cwd).parent / 'include' / 'types.h'
        headers.append((inc, inc.stat().st_mtime_ns, inc.read_bytes()))
        for job in jobs:
            (Path(job.cwd) / 'func.o').write_bytes(b'object')
        return [candidate_runner.CandidateResult(0, '', '', False, 0) for _ in jobs]
    monkeypatch.setattr(candidate_runner, 'run_batch', run)
    monkeypatch.setattr('decompnet.inline_helpers.check', lambda *args: None)
    sources = ['int entry(void){return 1;}', 'int entry(void){return 2;}']
    with compile_sessions.session():
        for _ in range(2):
            assert all(result.ok for result in compiler.compile_sources_batch(cfg, '', sources))
        assert headers[0] == headers[1]
        (include/'types.h').write_bytes(b'typedef long T;\n')
        assert all(result.ok for result in compiler.compile_sources_batch(cfg, '', sources))
        assert headers[2][0] == headers[1][0] and headers[2][2] == b'typedef long T;\n'
    assert not headers[0][0].exists()


def test_a_session_whose_scratch_folder_vanished_starts_a_new_one(builds):
    """Error reports: on Linux the compiler RAM workspace is in /dev/shm, which systemd empties when the user's last
    login ends; an attempt worker's lifelong session then failed every compile with FileNotFoundError."""
    import shutil
    cfg, calls, _ = builds
    with compile_sessions.session():
        compiler.compile_source(cfg, 'int x;', 'int entry(){return 1;}')
        gone = calls[-1][0]
        shutil.rmtree(gone)
        result = compiler.compile_source(cfg, 'int x;', 'int entry(){return 2;}')
        assert result.ok and calls[-1][0] != gone and calls[-1][0].is_dir()
        assert (calls[-1][0] / 'include' / 'context.h').read_text() == 'int x;'
