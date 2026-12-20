"""A compiler's own temp files stay in its compile folder: a stopped compile must not leave them in the user's."""
import os
import subprocess
import sys

import pytest

from decompnet import compiler

pytestmark = pytest.mark.skipif(os.name == 'nt', reason='a POSIX shell stands in for the compiler')

# What IDO's cc and SN's cc1n64 do: a scratch file in TMPDIR, deleted only when they finish.
SCRATCH = 'echo x > "$TMPDIR/ctmLEFT"; printf %s "$TMP|$TEMP"; sleep 30; rm "$TMPDIR/ctmLEFT"'


def test_stopped_compile_leaves_its_scratch_in_the_compile_folder(tmp_path, monkeypatch):
    system = tmp_path / 'system-temp'
    system.mkdir()
    monkeypatch.setenv('TMPDIR', str(system))
    work = tmp_path / 'work'
    work.mkdir()
    with pytest.raises(subprocess.TimeoutExpired):
        compiler._exec(compiler.CompilerConfig([], sandbox='none'), work, ['sh', '-c', SCRATCH], 1)
    assert (work / compiler.PRIVATE_TMP / 'ctmLEFT').is_file()
    assert not list(system.iterdir())


def test_compiler_sees_one_private_folder_for_every_temp_variable(tmp_path):
    proc = compiler._exec(compiler.CompilerConfig([], sandbox='none'), tmp_path,
                          ['sh', '-c', 'printf %s "$TMPDIR|$TMP|$TEMP"'], 10)
    folder = str(tmp_path / compiler.PRIVATE_TMP)
    assert proc.stdout == f'{folder}|{folder}|{folder}'


def test_bwrap_compiler_is_given_the_folder_as_it_sees_it(tmp_path):
    assert compiler._private_tmp(compiler.CompilerConfig([], sandbox='bwrap'), tmp_path)['TMPDIR'] == '/work/.tmp'
    assert (tmp_path / compiler.PRIVATE_TMP).is_dir()


def test_project_builds_keep_the_temp_folder_they_were_given(tmp_path, monkeypatch):
    """run_in builds a whole exported project in its own folder: no hidden folder of ours appears there."""
    monkeypatch.setenv('TMPDIR', '/caller/temp')
    proc = compiler.run_in(compiler.CompilerConfig([], sandbox='none'), tmp_path,
                           ['sh', '-c', 'printf %s "$TMPDIR"'], 10)
    assert proc.stdout == '/caller/temp'
    assert not (tmp_path / compiler.PRIVATE_TMP).exists()


def test_batch_jobs_each_get_their_own_folder(tmp_path, monkeypatch):
    from decompnet import candidate_runner
    from decompnet.app import mcp_gateway
    monkeypatch.setenv('DECOMP_COMPILER_TMPDIR', str(tmp_path))
    monkeypatch.setattr(mcp_gateway, 'program', lambda: sys.executable)
    seen = []
    def run_batch(jobs, **kwargs):
        seen.extend(jobs)
        return [candidate_runner.CandidateResult(id=job.id, exit_code=1, stdout='', stderr='', timed_out=False,
                                                 elapsed_ms=1, error='stub') for job in jobs]
    monkeypatch.setattr(candidate_runner, 'run_batch', run_batch)
    cfg = compiler.CompilerConfig(['cc', '-c', '{src}', '-o', '{obj}'], sandbox='none')
    compiler.compile_sources_batch(cfg, '', ['int a;', 'int b;'], trusted=True)
    assert len(seen) == 2
    for job in seen:
        assert job.env['TMPDIR'] == job.env['TMP'] == job.env['TEMP'] == f'{job.cwd}/{compiler.PRIVATE_TMP}'


def test_deep_search_stage_and_include_cache_use_compiler_scratch(tmp_path, monkeypatch):
    """A deep search's compiles went to the system temp folder, not the compiler RAM disk: fseventsd above 100%."""
    from decompnet.app import deep_judge_plan
    scratch = tmp_path / 'ram'
    monkeypatch.setenv('DECOMP_COMPILER_TMPDIR', str(scratch))
    assert compiler.scratch_parent() == scratch.resolve() and scratch.is_dir()
    monkeypatch.setattr(deep_judge_plan, '_CACHE_ROOT', None)
    root = deep_judge_plan._cache_root()
    try:
        assert root.parent == scratch.resolve()
    finally:
        deep_judge_plan._cleanup_include_cache()


def test_scratch_parent_falls_back_to_the_home_then_the_system(tmp_path, monkeypatch):
    monkeypatch.delenv('DECOMP_COMPILER_TMPDIR', raising=False)
    monkeypatch.setenv('DECOMP_HOME', str(tmp_path))
    assert compiler.scratch_parent() == (tmp_path / '.decomp' / 'compiler-tmp').resolve()
    monkeypatch.delenv('DECOMP_HOME')
    assert compiler.scratch_parent() is None
