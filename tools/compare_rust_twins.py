"""Time the draft pass on a sample of open functions and keep its proposals, to compare the Rust-routed run with the Python one.

    DECOMP_RUST_TWINS=0 uv run python tools/compare_rust_twins.py run python.json --functions 120
    uv run python tools/compare_rust_twins.py run routed.json --functions 120
    uv run python tools/compare_rust_twins.py compare python.json routed.json

`run` draws the same functions as tools/verify_rust_twins.py (same `--seed`, `--per-project`, read-only from the home's project
databases), runs `draft_repairs._variants` on each with no limit, and writes each function's proposals (the text of every
child, in order) with the seconds it took. `compare` says whether two runs proposed exactly the same children for every
function, and how long each took in total and per function. The routed run is the app's own (app/rust_twins.py routes every
module in rust_twins.json to its Rust twin); DECOMP_RUST_TWINS=0 is the Python-only run. Nothing about the games is kept in
the files except the proposals' text: keep them out of the repository."""
import argparse
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))


def run(options):
    import verify_rust_twins

    from decompnet.app import draft_repairs
    sys.setrecursionlimit(10000)
    saved = Path(options.sample) if options.sample else None
    if saved and saved.exists():
        functions = json.loads(saved.read_text(encoding='utf-8'))   # the home's functions change under a running app: freeze them
    else:
        functions = verify_rust_twins.sample(options.home, options.functions, options.per_project, options.seed)
        if saved:
            saved.write_text(json.dumps(functions), encoding='utf-8')
    if options.names:
        functions = [item for item in functions if item['name'] in options.names.split(',')]
    out, total, cpu_started = {}, 0.0, time.process_time()
    for index, item in enumerate(functions):
        started = time.perf_counter()
        try:
            answer = draft_repairs._variants(item['source'], item['name'], item['arch'], item['asm'], (), None, limit=None,
                                             header=item.get('header', ''))
            proposals = [text if isinstance(text, str) else repr(text) for text in answer]
        except Exception as error:
            proposals = [f'raised {type(error).__name__}']
        seconds = time.perf_counter() - started
        total += seconds
        out[f'{index}:{item["name"]}'] = dict(seconds=round(seconds, 3), proposals=proposals)
    Path(options.output).write_text(json.dumps(dict(total=round(total, 2), cpu=round(time.process_time() - cpu_started, 2), rust=os.environ.get('DECOMP_RUST_TWINS') != '0',
                                                    functions=out)), encoding='utf-8')
    print(f'{len(out)} functions, {total:.1f} s ({time.process_time() - cpu_started:.1f} s of CPU), {sum(len(v["proposals"]) for v in out.values())} proposals')


def compare(options):
    first, second = (json.loads(Path(path).read_text(encoding='utf-8')) for path in (options.first, options.second))
    # the order of children varies between two Python runs (set iteration under a random hash seed), so the children are compared
    # as multisets; `reordered` counts the functions whose children came in another order
    both = [name for name in first['functions'] if name in second['functions']]
    if len(both) != len(first['functions']) or len(both) != len(second['functions']):
        print(f'the runs sampled different functions ({len(both)} in common): run both with the same --sample file')
        return 2
    differing = [name for name in both
                 if sorted(first['functions'][name]['proposals']) != sorted(second['functions'][name]['proposals'])]
    reordered = sum(first['functions'][name]['proposals'] != second['functions'][name]['proposals'] for name in both) - len(differing)
    print(f'CPU {first.get("cpu")} s vs {second.get("cpu")} s')
    print(f'{first["total"]} s ({options.first}) vs {second["total"]} s ({options.second}); '
          f'{len(first["functions"])} functions, {len(differing)} with different proposals, {reordered} only reordered')
    for name in differing[:20]:
        a, b = first['functions'][name]['proposals'], second['functions'][name]['proposals']
        print(f'  {name}: {len(a)} vs {len(b)} proposals; only in first {len(set(a) - set(b))}, only in second {len(set(b) - set(a))}'
              )
    return 1 if differing else 0


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest='command', required=True)
    runner = sub.add_parser('run')
    runner.add_argument('output')
    runner.add_argument('--home', default='~/Decomp-RetroReversing-dev')
    runner.add_argument('--functions', type=int, default=120)
    runner.add_argument('--per-project', type=int, default=2)
    runner.add_argument('--seed', type=int, default=0)
    runner.add_argument('--sample', help='a file holding the sampled functions: read when it exists, else written (C and assembly of the games: keep it out of the repository)')
    runner.add_argument('--names', help='only these functions of the sample (comma-separated)')
    comparer = sub.add_parser('compare')
    comparer.add_argument('first')
    comparer.add_argument('second')
    options = parser.parse_args()
    sys.exit(compare(options) if options.command == 'compare' else run(options))


if __name__ == '__main__':
    main()
