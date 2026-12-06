#!/usr/bin/env python3
"""Time the draft pass (app/draft_repairs.py `variants`) on one large synthetic function, per repair backend.

    python tools/repair_backend_benchmark.py write FILE.c [--kb 15]       # the synthetic source (deterministic, made-up)
    python tools/repair_backend_benchmark.py run FILE.c --config NAME [--repeat 3] [--json OUT]
    python tools/repair_backend_benchmark.py all FILE.c --oracle SRC --lib LIB [--repeat 3] [--json OUT]

Configurations (`run --config`, each in its own process because the backend is chosen when a process starts):
  python-pure      the Python package with no Rust at all (DECOMP_RUST_CORE=0): what an install without cargo runs
  python-rust      the Python package with the Rust library beside it (its registry's Rust twins, app/rust_twins.py,
                   app/repair_batch.py): what an install with cargo runs today; `-nobatch` with DECOMP_REPAIR_BATCH=0
  rust             `decompnet.repairs` on the Rust library for every call; `-nobatch` likewise

For `rust` the app still imports `decomprepair` (stage B rewrites those imports), so this tool points the name
`decomprepair` at the shim's Rust modules in its own process (`redirect`), and gives app/repair_batch.py the shim's library;
nothing in the app changes. The source is generated: loops, a switch, globals, struct fields through pointers, calls, no game
data."""
from __future__ import annotations

import argparse
import hashlib
import importlib.abc
import importlib.machinery
import json
import os
import random
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

HEADER = """typedef signed char s8;
typedef unsigned char u8;
typedef signed short s16;
typedef unsigned short u16;
typedef signed int s32;
typedef unsigned int u32;
typedef float f32;
typedef struct Actor { s16 flags; s16 state; s32 timer; f32 x, y, z; f32 vx, vy, vz; struct Actor *next; u8 kind; u8 hp; u16 id; s32 data[8]; } Actor;
typedef struct World { Actor *head; s32 count; s32 frame; u32 seed; s32 table[16]; } World;
extern World gWorld;
extern s32 gScore;
extern s32 gMode;
extern u8 gInput[4];
extern f32 gGravity;
extern s16 gLookup[64];
extern s32 rand_next(u32 *seed);
extern void actor_kill(Actor *a);
extern void sound_play(s32 id, s32 volume);
extern f32 sqrtf(f32 x);
"""


def synthetic(kb: float = 15, seed: int = 7) -> tuple[str, str]:
    """(header, source) of one function of about `kb` KB: made-up code shaped like a decompiled game update loop."""
    rng = random.Random(seed)
    body = []
    pieces = 0
    while sum(len(x) for x in body) < kb * 1024:
        pieces += 1
        k = pieces
        shape = rng.randrange(6)
        if shape == 0:
            body.append(f"""    for (i = 0; i < {rng.randrange(4, 16)}; i++) {{
        t{k % 4} = gWorld.table[i] * {rng.randrange(2, 9)} + gLookup[(i + {k}) & 0x3F];
        if (t{k % 4} > {rng.randrange(100, 900)}) {{
            gWorld.table[i] = t{k % 4} >> {rng.randrange(1, 4)};
            gScore += t{k % 4} & 0xFF;
        }} else {{
            gWorld.table[i] -= {rng.randrange(1, 7)};
        }}
    }}
""")
        elif shape == 1:
            cases = ''.join(f"""        case {c}:
            a->timer += {rng.randrange(1, 50)};
            a->hp = (u8)(a->hp - {rng.randrange(1, 5)});
            if (a->hp == 0) {{
                actor_kill(a);
            }}
            break;
""" for c in range(rng.randrange(4, 9)))
            body.append(f"""    for (a = gWorld.head; a != 0; a = a->next) {{
        switch (a->state) {{
{cases}        default:
            a->state = {rng.randrange(0, 4)};
            break;
        }}
    }}
""")
        elif shape == 2:
            body.append(f"""    if (gInput[{k % 4}] & {1 << rng.randrange(0, 8)}) {{
        a = gWorld.head;
        while (a != 0 && a->kind != {rng.randrange(1, 9)}) {{
            a = a->next;
        }}
        if (a != 0) {{
            a->vy += gGravity * {rng.randrange(1, 5)}.0f;
            a->y += a->vy;
            if (a->y < 0.0f) {{
                a->y = 0.0f;
                a->vy = -a->vy * 0.5f;
                sound_play({rng.randrange(1, 40)}, {rng.randrange(10, 127)});
            }}
        }}
    }}
""")
        elif shape == 3:
            body.append(f"""    t{k % 4} = rand_next(&gWorld.seed) % {rng.randrange(3, 30)};
    if (t{k % 4} == {rng.randrange(0, 3)} && gMode != {rng.randrange(0, 5)}) {{
        gWorld.frame += {rng.randrange(1, 4)};
        dist = sqrtf(px * px + py * py) * {rng.randrange(2, 9)}.5f;
        if (dist > {rng.randrange(10, 99)}.0f) {{
            gScore -= (s32)dist;
        }}
    }}
""")
        elif shape == 4:
            body.append(f"""    for (j = 0; j < 8; j++) {{
        if (gWorld.head != 0) {{
            gWorld.head->data[j] = (gWorld.head->data[j] << {rng.randrange(1, 4)}) | (j & {rng.randrange(1, 8)});
            sum += gWorld.head->data[j];
        }}
    }}
    if (sum > {rng.randrange(1000, 9000)}) {{
        sum = {rng.randrange(0, 99)};
    }}
""")
        else:
            body.append(f"""    do {{
        count--;
        flags ^= {hex(rng.randrange(1, 0xFFFF))};
        if ((flags & {hex(1 << rng.randrange(0, 15))}) != 0) {{
            gWorld.count++;
        }}
    }} while (count > {rng.randrange(0, 5)});
""")
    source = f"""s32 world_update(World *w, s32 mode) {{
    Actor *a;
    s32 i;
    s32 j;
    s32 t0;
    s32 t1;
    s32 t2;
    s32 t3;
    s32 sum;
    s32 count;
    u32 flags;
    f32 px;
    f32 py;
    f32 dist;

    sum = 0;
    count = mode + 3;
    flags = w->seed;
    px = w->head != 0 ? w->head->x : 0.0f;
    py = w->head != 0 ? w->head->z : 0.0f;
{''.join(body)}    w->count = gWorld.count;
    return sum + gScore;
}}
"""
    return HEADER, source


class _Redirect(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    """In this process only: `decomprepair` and `decomprepair.<module>` are the shim's modules."""

    def find_spec(self, fullname, path=None, target=None):
        if fullname == 'decomprepair' or fullname.startswith('decomprepair.'):
            return importlib.machinery.ModuleSpec(fullname, self, is_package=fullname == 'decomprepair')

    def create_module(self, spec):
        import decompnet.repairs as repairs
        if spec.name == 'decomprepair':
            return repairs
        name = spec.name.split('.', 1)[1]
        if name.startswith('_') or name.startswith('permuter') or name == 'native_build':
            raise ImportError(f'{spec.name} has no Rust form (benchmark redirect)')
        return getattr(repairs, name)

    def exec_module(self, module):
        pass


def bridge_list(folder: Path) -> set[str]:
    """The `module.function`s the recordings in `folder` (tools/repair_differential.py) show the shim can not carry: an
    object for an answer (a dataclass such as integer_repair_support.View) or an argument with no wire form."""
    out = set()
    for path in folder.glob('record-*.jsonl'):
        for line in path.read_text(encoding='utf-8').splitlines():
            record = json.loads(line)
            if record.get('summary'):
                out.update(record.get('skipped_unencodable', {}))
            elif record.get('untaggable_result') or 'object' in json.dumps(record.get('result', ''))[:40]:
                out.add(record['f'])
    return out


def _oracle_package(folder: Path):
    """The Python library loaded a second time as `decomprepair_oracle` (so `decomprepair` can name the shim meanwhile)."""
    import importlib.util
    spec = importlib.util.spec_from_file_location('decomprepair_oracle', folder / '__init__.py', submodule_search_locations=[str(folder)])
    package = importlib.util.module_from_spec(spec)
    sys.modules['decomprepair_oracle'] = package
    spec.loader.exec_module(package)
    return package


BRIDGED = []
FELL_BACK = {}


def redirect():
    """`decomprepair` is the shim on the Rust library. With REPAIR_BENCH_BRIDGE=<recordings>, what the shim can't carry runs on
    a second copy of the Python library instead, and is counted: the functions whose answers or arguments are objects (from the
    recordings), and any call the shim refuses (NoRustTwin, RepairDeclined). Without it a refused call raises, as it would in
    the app."""
    sys.meta_path.insert(0, _Redirect())
    bridge = os.environ.get('REPAIR_BENCH_BRIDGE')
    if bridge:
        import collections
        import functools
        import importlib
        oracle = Path(os.environ['REPAIR_BENCH_ORACLE']) / 'decomprepair'
        _oracle_package(oracle)
        from decompnet.repairs import _rust
        objects = bridge_list(Path(bridge))
        counts = collections.Counter()
        FELL_BACK['counts'] = counts
        original_getattr = _rust.RustModule.__getattr__

        def patched(self, attribute):
            value = original_getattr(self, attribute)
            module_name = self.__dict__['_library_module']
            qualified = f'{module_name}.{attribute}'
            if not callable(value) or module_name == 'registry':
                return value
            try:
                python = getattr(importlib.import_module(f'decomprepair_oracle.{module_name}'), attribute)
            except (AttributeError, ImportError):
                return value
            if qualified in objects:
                BRIDGED.append(qualified)
                self.__dict__[attribute] = python
                return python

            @functools.wraps(value)
            def fallback(*args, **kwargs):
                try:
                    return value(*args, **kwargs)
                except (_rust.NoRustTwin, _rust.RepairDeclined) as error:
                    counts[(type(error).__name__, qualified)] += 1
                    return python(*args, **kwargs)
            self.__dict__[attribute] = fallback
            return fallback
        _rust.RustModule.__getattr__ = patched
    from decompnet.app import repair_batch
    from decompnet.repairs import _library

    def library():
        if os.environ.get('DECOMP_REPAIR_BATCH') == '0':
            return None
        lib = _library.load()
        run = lib.json_calls.get('decomprepair_run_many_json')
        return (run, lib.free) if run is not None else None
    repair_batch._STATE.clear()
    repair_batch._library = library


def run(path: Path, config: str, repeat: int) -> dict:
    if config.startswith('rust'):
        redirect()
    from decompnet.app import draft_repairs
    text = path.read_text(encoding='utf-8')
    header, _, source = text.partition('/* --- function --- */\n')
    times, outputs = [], None
    prefetched = []
    for _ in range(repeat):
        if config.startswith('rust'):
            # each repeat starts with the shim's memo empty, so a repeat is not answered by the one before it
            from decompnet.repairs import _rust, _wire
            for memo, *_rest in _rust.MEMOS.values():
                memo.answers.clear()
            _wire._TEXTS.clear()
        started = time.perf_counter()
        if config.startswith('rust') and os.environ.get('REPAIR_BENCH_PREFETCH') == '1':
            from decompnet.repairs import _rust
            prefetched.append(_rust.prefetch(dict(source=source, name='world_update', header=header, arch='mips', asm='',
                                                  flags=()), threads=int(os.environ.get('DECOMP_REPAIR_BATCH_THREADS') or 4)))
        out = draft_repairs.variants(source, 'world_update', 'mips', '', (), None, limit=None, header=header)
        times.append(time.perf_counter() - started)
        outputs = out
    digest = hashlib.sha256('\n\0'.join(sorted(outputs)).encode()).hexdigest()[:16]
    stats = {}
    try:
        import decompnet.repairs as repairs
        stats = {kind: sum(v.values()) for kind, v in repairs.stats().items()} if config.startswith('rust') else {}
    except Exception:  # noqa: BLE001
        pass
    return {'config': config, 'times_s': [round(t, 3) for t in times], 'proposals': len(outputs), 'digest': digest,
            'source_bytes': len(source), 'shim_calls': stats, 'prefetched': prefetched, 'bridged_to_python': sorted(set(BRIDGED)),
            'fell_back_to_python': {f'{k[0]} {k[1]}': v for k, v in FELL_BACK.get('counts', {}).items()},
            'outputs_file': _save(outputs, config)}


def _save(outputs, config):
    folder = os.environ.get('REPAIR_BENCH_OUT')
    if not folder:
        return None
    path = Path(folder) / f'proposals-{config}.json'
    path.write_text(json.dumps(sorted(outputs)), encoding='utf-8')
    return str(path)


CONFIGS = {
    'python-pure': {'DECOMP_RUST_CORE': '0', 'DECOMP_REPAIR_BACKEND': 'python'},
    'python-rust': {'DECOMP_RUST_CORE': '1', 'DECOMP_REPAIR_BACKEND': 'python', 'DECOMP_REPAIR_BATCH': '1'},
    'python-rust-nobatch': {'DECOMP_RUST_CORE': '1', 'DECOMP_REPAIR_BACKEND': 'python', 'DECOMP_REPAIR_BATCH': '0'},
    'rust': {'DECOMP_REPAIR_BACKEND': 'rust', 'DECOMP_REPAIR_BATCH': '1'},
    'rust-nobatch': {'DECOMP_REPAIR_BACKEND': 'rust', 'DECOMP_REPAIR_BATCH': '0'},
    'rust-bridged': {'DECOMP_REPAIR_BACKEND': 'rust', 'DECOMP_REPAIR_BATCH': '1', 'DECOMP_RUST_CORE': '0'},
    'rust-bridged-prefetch': {'DECOMP_REPAIR_BACKEND': 'rust', 'DECOMP_REPAIR_BATCH': '1', 'DECOMP_RUST_CORE': '0',
                              'REPAIR_BENCH_PREFETCH': '1'},
    'rust-bridged-nobatch': {'DECOMP_REPAIR_BACKEND': 'rust', 'DECOMP_REPAIR_BATCH': '0', 'DECOMP_RUST_CORE': '0'},
}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    sub = parser.add_subparsers(dest='command', required=True)
    w = sub.add_parser('write')
    w.add_argument('file', type=Path)
    w.add_argument('--kb', type=float, default=15)
    r = sub.add_parser('run')
    r.add_argument('file', type=Path)
    r.add_argument('--config', choices=sorted(CONFIGS), required=True)
    r.add_argument('--repeat', type=int, default=3)
    a = sub.add_parser('all')
    a.add_argument('file', type=Path)
    a.add_argument('--oracle', type=Path, required=True, help='the src folder of decomp-repair v0.6.716')
    a.add_argument('--lib', type=Path, required=True)
    a.add_argument('--repeat', type=int, default=3)
    a.add_argument('--json', type=Path)
    a.add_argument('--configs', default=','.join(CONFIGS))
    a.add_argument('--bridge', type=Path, help='recordings (tools/repair_differential.py) for the -bridged configurations')
    args = parser.parse_args(argv)
    if args.command == 'write':
        header, source = synthetic(args.kb)
        args.file.write_text(header + '/* --- function --- */\n' + source, encoding='utf-8')
        print(f'{len(source)} bytes of function, {len(source.splitlines())} lines')
        return 0
    if args.command == 'run':
        print(json.dumps(run(args.file, args.config, args.repeat)))
        return 0
    results = []
    for config in args.configs.split(','):
        env = dict(os.environ, **CONFIGS[config], PYTHONPATH=f'{args.oracle}{os.pathsep}{ROOT / "tools"}',
                   DECOMP_REPAIR_LIB=str(args.lib), REPAIR_BENCH_ORACLE=str(args.oracle))
        if 'bridged' in config:
            env['REPAIR_BENCH_BRIDGE'] = str(args.bridge)
        done = subprocess.run([sys.executable, __file__, 'run', str(args.file), '--config', config, '--repeat', str(args.repeat)],
                              env=env, capture_output=True, text=True)
        line = (done.stdout.strip().splitlines() or [''])[-1]
        try:
            results.append(json.loads(line))
        except ValueError:
            results.append({'config': config, 'error': (done.stderr or done.stdout)[-1500:]})
        print(json.dumps(results[-1]), flush=True)
    if args.json:
        args.json.write_text(json.dumps(results, indent=1), encoding='utf-8')
    return 0


if __name__ == '__main__':
    sys.exit(main())
