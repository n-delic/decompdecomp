"""Replay identical agent submissions through a real compiler and judge in fresh projects.

Run once against each checkout with that checkout's src on PYTHONPATH. The optional
follow-up simulates a helper choosing the existing local repair tool on every miss.
No AI requests are made. Only scratch data and the installed compiler are used.
"""
import argparse
import hashlib
import json
import os
import statistics
import tempfile
import time
from pathlib import Path

from decompnet import compile_timing, compiler, elfobj, scoring, toolchains
from decompnet.app import agent_local_pass, agent_tokens, tools
from decompnet.app.engine import RomNetwork
from decompnet.project import compiler_config

FLAGS = ['-O2', '-G0', '-mips3', '-mgp32', '-mfp32']
# Freeze submissions independently of repair discovery. Include misses that require
# repairs with more than one kind of instruction evidence, and wide misses as controls.
CASES = {
    'add_immediate': ('int f(int x) { return x + 60; }', '60', '61'),
    'large_immediate': ('int f(int x) { return x + 999999; }', '999999', '999998'),
    'bit_mask': ('unsigned f(unsigned x) { return x & 1023; }', '1023', '1022'),
    'compare_bound': ('int f(int x) { return x < 61; }', '61', '62'),
    'global_store': ('void f(int *p) { *p = 60; }', '60', '61'),
    'indexed_store': ('void f(int *p, int n) { p[n] = 71; }', '71', '72'),
    'byte_load': ('int f(const unsigned char *p) { return *p + 1; }', 'unsigned char', 'signed char'),
    'shift_width': ('int f(unsigned x) { return x >> 6; }', '>> 6', '>> 7'),
    'branch_store': ('void f(int *p, int x) { if (x < 0) *p = 21; else *p = x; }', '*p = 21', '*p = 22'),
    'store_order': ('void f(int *p, int a, int b) { p[0] = a; p[1] = b; }',
                    'p[0] = a; p[1] = b;', 'p[1] = b; p[0] = a;'),
    'loop_bound': ('int f(int *p) { int i, s = 0; for (i = 0; i < 6; i++) s += p[i]; return s; }',
                   'i < 6', 'i < 7'),
    'wide_miss': ('int f(int a) { return (a * 13) ^ (a >> 5); }', '(a * 13) ^ (a >> 5)', 'a'),
}


def setup(root):
    net = RomNetwork(root / 'benchmark.db', root)
    image = bytes(16)
    (root / 'game.rom').write_bytes(image)
    cfg = dict(kind='rom', platform='n64', big_endian=True, rom={'file': 'game.rom'},
               segments=[{'name': 'main', 'rom_start': 0, 'rom_end': len(image), 'vram': 0x80001000}],
               compiler=dict(toolchain='gcc-2.7.2-kmc', flags=FLAGS))
    with net.store.tx() as db:
        db.execute("INSERT INTO projects(id,slug,name,arch,big_endian,root,config) VALUES(1,'bench','Synthetic','mips',1,?,?)",
                   (str(root), json.dumps(cfg)))
        db.execute("INSERT INTO context_versions(project_id,unit,version,header) VALUES(1,'',1,'')")
        for i, (name, (target, _, _)) in enumerate(CASES.items()):
            result = compiler.compile_source(compiler_config(root, cfg), '', target.replace(' f(', f' {name}('))
            if not result.ok:
                raise RuntimeError(result.log)
            body = elfobj.extract_function(result.obj, name)
            db.execute("INSERT INTO functions(project_id,name,status,n_insns,size,target,relocs,asm,vram,rom_offset) "
                       "VALUES(1,?,'open',?,?,?,'[]',?,?,0)",
                       (name, len(body.code) // 4, len(body.code), body.code,
                        '\n'.join(insn.text for insn in scoring.disassemble(body)), 0x80001000 + i * 256))
    net._roms[1] = (image, [])
    return net


def run(root, follow_up):
    root.mkdir()
    net = setup(root)
    agent_local_pass.configure(net, {})
    results = []
    for name, (target, old, new) in CASES.items():
        source = target.replace(old, new).replace(' f(', f' {name}(')
        agent, _ = net.local_agent('repair-benchmark-' + name)
        net.claim_row(agent, 'bench', name)
        invocations = compile_timing.snapshot().get("invocations", 0)
        started = time.perf_counter()
        reply = tools.call(net, agent, 'bench', 'compile_and_diff', {'function': name, 'source': source})
        first_seconds = time.perf_counter() - started
        if reply.startswith('error:') or 'COMPILE ERROR' in reply:
            raise RuntimeError(f'{name}: {reply}')
        fn = net._function(name, 'bench')
        first_match = fn['status'] == 'matched'
        calls = 1
        if follow_up and not first_match:
            _, revision = agent_tokens.candidate(net, agent, 'bench', name)
            reply = tools.call(net, agent, 'bench', 'try_local_repairs',
                               {'function': name, 'revision': revision, 'max_trials': 3})
            if reply.startswith('error:'):
                raise RuntimeError(f'{name}: {reply}')
            calls += 1
        elapsed = time.perf_counter() - started
        fn = net._function(name, 'bench')
        attempts = net.project_store('bench').all(
            'SELECT score, compiled FROM attempts WHERE function_id=? ORDER BY id', fn['id'])
        if not attempts:
            raise RuntimeError(f'{name}: no submissions were judged')
        results.append(dict(case=name, revision=hashlib.sha256(source.encode()).hexdigest()[:20],
                            initial_score=attempts[0]['score'], best_score=fn['best_score'], first_match=first_match,
                            matched=fn['status'] == 'matched', calls=calls,
                            compiler_runs=compile_timing.snapshot().get("invocations", 0) - invocations,
                            attempts=sum(bool(item['compiled']) for item in attempts),
                            first_seconds=round(first_seconds, 4), seconds=round(elapsed, 4)))
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repeats', type=int, default=3)
    parser.add_argument('--follow-up', action='store_true')
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error("use at least one repeat")
    if not toolchains.installed('gcc-2.7.2-kmc'):
        parser.error('install the pinned gcc-2.7.2-kmc compiler before running the benchmark')
    with tempfile.TemporaryDirectory(prefix='agent-repair-benchmark-') as scratch:
        os.environ.update(DECOMP_HOME=scratch, DECOMP_WINDOW='0', DECOMP_TRAY='0', DECOMP_AUTO_TOOLS='off',
                          DECOMP_REPAIR_ANALYSIS='off', DECOMP_OBJECT_CACHE_MB='0', DECOMP_ATTEMPT_WORKERS='0',
                          DECOMP_OFFLOAD='0', DECOMP_MCP_GATEWAY='0')
        runs = [run(Path(scratch) / str(i), args.follow_up) for i in range(args.repeats)]
    print(json.dumps({'flags': FLAGS, 'runs': runs, 'median_wall_seconds': round(statistics.median(
        sum(row['seconds'] for row in results) for results in runs), 4)}, indent=2))


if __name__ == '__main__':
    main()
