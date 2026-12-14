"""Old GCC's steps without its driver: only where a probe proves the same object, and the same results after."""
import os

import pytest

from decompnet import compiler, direct_gcc, elfobj, toolchains


def test_other_drivers_and_sandboxes_keep_the_driver(monkeypatch):
    gcc = ['/t/gcc', '-B/t/', '-c', '{src}', '-o', '{obj}']
    assert direct_gcc.eligible(gcc, 'none')
    assert not direct_gcc.eligible(gcc, 'bwrap') and not direct_gcc.eligible(gcc, 'wsl')
    assert not direct_gcc.eligible(['/t/cc', '-B/t/', '-c', 'x.c', '-o', 'x.o'], 'none')  # (IDO, others)
    assert not direct_gcc.eligible(['/t/gcc', '-c', 'x.c', '-o', 'x.o'], 'none')  # no -B: steps found on PATH
    monkeypatch.setenv('DECOMP_DIRECT_GCC', '0')
    assert direct_gcc.plan(gcc, '/w', 'none') is None


@pytest.mark.skipif(not toolchains.installed('gcc-2.7.2-kmc'), reason='needs the pinned KMC GCC')
def test_direct_steps_build_what_the_driver_builds(tmp_path, monkeypatch):
    from decompnet.project import compiler_config
    cfg = compiler_config(tmp_path, {'kind': 'rom', 'platform': 'n64', 'big_endian': True,
                                     'compiler': {'toolchain': 'gcc-2.7.2-kmc', 'flags': ['-G0', '-mips3', '-O2']}})
    sources = ['int f(int x){int i,s=0;for(i=0;i<x;i++)s+=i*%d^x;return s;}' % n for n in range(3, 9)]
    sources += ['float f(float *p,int n){float s=0;while(n--)s+=*p++*1.5f;return s;}',
                'int f(int x){return undefined_name + x;}']  # fails both ways
    results = {}
    for mode in ('0', '1'):
        monkeypatch.setenv('DECOMP_DIRECT_GCC', mode)
        results[mode] = [(r.ok, elfobj.extract_function(r.obj, 'f').code if r.ok else None)
                         for r in (compiler.compile_source(cfg, 'typedef int T;', s) for s in sources)]
    assert results['0'] == results['1'] and results['1'][-1] == (False, None)
    assert any(plan is not None for plan in direct_gcc._PLANS.values())
    assert os.environ['DECOMP_DIRECT_GCC'] == '1'


AGBCC_SOURCES = [
    'int f(int x){int i,s=0;for(i=0;i<x;i++)s+=i*3^x;return s;}',
    '/* a comment */ int f(int *p,int n){int s=0;while(n--)s+=*p++; // and another\n return s;}',
    '#define K 7\nint f(int x){return x*K + LIMIT;}',
    'int f(T x){return x + LIMIT;}',
    'int f(int x){return undefined_name + x;}',  # fails both ways
]


@pytest.mark.skipif(not (toolchains.installed('agbcc') and toolchains.installed('arm-gnu')), reason='needs agbcc')
@pytest.mark.parametrize('toolchain', ['agbcc', 'old_agbcc', 'agbcc_arm'])
def test_agbcc_runs_without_its_shell_and_builds_the_same_objects(tmp_path, monkeypatch, toolchain):
    from decompnet.project import compiler_config
    cfg = compiler_config(tmp_path, {'kind': 'rom', 'platform': 'gba', 'big_endian': False,
                                     'compiler': {'toolchain': toolchain, 'flags': ['-mthumb-interwork', '-O2']
                                                  if toolchain != 'agbcc_arm' else ['-O2']}})
    if compiler._sandbox_mode(cfg) != 'none':
        pytest.skip('a sandboxed compile keeps the shell command')
    context = 'typedef int T;\n#define LIMIT 9\n'
    results = {}
    for mode in ('0', '1'):
        monkeypatch.setenv('DECOMP_DIRECT_GCC', mode)
        results[mode] = [(r.ok, elfobj.extract_function(r.obj, 'f').code if r.ok else None)
                         for r in (compiler.compile_source(cfg, context, s) for s in AGBCC_SOURCES)]
    assert results['0'] == results['1']
    assert results['1'][0][0] and results['1'][-1] == (False, None)
    learned = [plan for template, plan in direct_gcc._PLANS.items() if template[0] == '/bin/sh' and plan]
    assert learned and all([os.path.basename(step[0]) for step in plan][0] == 'cc1' for plan in learned)
