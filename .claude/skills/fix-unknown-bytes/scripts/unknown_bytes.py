"""List a ROM project's unknown bytes as the ROM Explorer would, from read-only copies, grouped by what is around them.

    python unknown_bytes.py PROJECT [--home DIR] [--work DIR] [--top N] [--at 0xOFFSET ...] [--rescan]

It backs up the project's database read-only into --work (never touching the live one), runs the same recognisers
the scan worker runs (resource_catalog, the console's asset_regions) and rom.explorer.analyse, caches the report as
report.pickle in --work, and prints:
  - the totals by kind and the unknown byte count;
  - the unknown regions grouped by (kind before, kind after, size), so ~350 identical tails show as one line;
  - the largest unknown regions, each with its neighbours, mappings and first bytes;
  - with --at, every region containing each offset, with all of its evidence.
Run it with the Python of a checkout whose decompnet and decompassets you are testing.
"""
from __future__ import annotations

import argparse
import collections
import json
import os
import pickle
import sqlite3
import subprocess
import sys
import time
from pathlib import Path


def live(home: Path, slug: str) -> tuple[dict, Path]:
    main = home / '.decomp' / 'decomp.db'
    con = sqlite3.connect(f'file:{main}?mode=ro', uri=True)
    con.row_factory = sqlite3.Row
    row = con.execute('SELECT id,slug,root,arch,big_endian,config FROM projects WHERE slug=? OR name=? OR id=?',
                      (slug, slug, slug)).fetchone()
    if row is None:
        sys.exit(f'No project {slug!r} in {main}. Slugs: ' +
                 ', '.join(r[0] for r in con.execute('SELECT slug FROM projects ORDER BY slug')))
    return dict(row), home / '.decomp' / 'project-databases' / f"{row['id']}.sqlite3"


def copy(database: Path, work: Path) -> Path:
    out = work / 'project.sqlite3'
    if out.exists():
        out.unlink()
    # The sqlite3 CLI's .backup through a read-only URI: the live database is never opened for writing.
    subprocess.run(['sqlite3', f'file:{database}?mode=ro', f'.backup {out}'], check=True)
    return out


def scan(project: dict, database: Path) -> tuple[dict, bytes]:
    from decompnet import arch, consoles
    from decompnet.rom import resource_catalog
    from decompnet.rom.explorer import analyse

    con = sqlite3.connect(database)
    con.row_factory = sqlite3.Row
    cfg = json.loads(con.execute('SELECT config FROM projects WHERE id=?', (project['id'],)).fetchone()[0]
                     or project['config'])
    functions = [dict(r) for r in con.execute(
        'SELECT name,vram,rom_offset,size,unit,relocs FROM functions WHERE project_id=? AND gone_mark IS NULL',
        (project['id'],))]
    for f in functions:
        f['relocs'] = json.loads(f['relocs'] or '[]')
    symbols = [dict(r) for r in con.execute('SELECT name,address,size,kind FROM symbols WHERE project_id=?',
                                            (project['id'],))]
    image_path = Path(project['root']) / cfg['rom']['file']
    image = image_path.read_bytes()
    console = consoles.get(cfg.get('platform') or cfg['rom'].get('platform'))
    big_endian = bool(cfg.get('big_endian', project['big_endian']))
    segments = cfg['segments']
    started = time.time()
    assets = resource_catalog.regions(image) + console.asset_regions(
        image, context=dict(functions=functions, symbols=symbols, segments=segments, gp=cfg.get('gp', 0)))
    report = analyse(image, segments, functions, symbols, big_endian=big_endian, assets=assets,
                     header=console.rom_header, capstone=arch.get(project['arch']).capstone.get(big_endian),
                     bss=console.bss_start(image))
    report['seconds'] = round(time.time() - started, 1)
    report['image'] = str(image_path)
    return report, image


def label(row):
    if not row:
        return None
    asset = row.get('detected_asset') or {}
    return asset.get('label') or (row['evidence'][0].get('label') if row['evidence'] else None)


def describe(row, image, rows, index):
    before = rows[index - 1] if index else None
    after = rows[index + 1] if index + 1 < len(rows) else None
    lines = [f"{row['start']:#x}-{row['end']:#x} {row['size']} bytes {row['kind']}/{row['confidence']} "
             f"in {[m['segment'] for m in row['mappings']] or 'no segment'}",
             f"  before: {before and before['kind']} {label(before)!r} at {before and hex(before['start'])}",
             f"  after:  {after and after['kind']} {label(after)!r} at {after and hex(after['start'])}",
             f"  bytes:  {image[row['start']:row['start'] + 48].hex(' ', 4)}"]
    return '\n'.join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('project')
    parser.add_argument('--home', type=Path, help='the data home (default: the running dev app\'s, else ~/Decomp-RetroReversing-dev)')
    parser.add_argument('--work', type=Path, default=Path(os.environ.get('TMPDIR', '/tmp')) / 'unknown-bytes')
    parser.add_argument('--top', type=int, default=25)
    parser.add_argument('--at', action='append', default=[], help='show every region containing this ROM offset')
    parser.add_argument('--rescan', action='store_true', help='scan again even if a cached report exists')
    args = parser.parse_args()
    home = args.home or Path(os.environ.get('DECOMP_HOME') or Path.home() / 'Decomp-RetroReversing-dev')
    project, database = live(home, args.project)
    work = args.work / project['slug']
    work.mkdir(parents=True, exist_ok=True)
    cached = work / 'report.pickle'
    if cached.exists() and not args.rescan:
        report = pickle.loads(cached.read_bytes())
        image = Path(report['image']).read_bytes()
        print(f'(cached report from {cached}; --rescan after changing a recogniser)')
    else:
        report, image = scan(project, copy(database, work))
        cached.write_bytes(pickle.dumps(report))
    rows = report['regions']
    unknown = [i for i, r in enumerate(rows) if r['kind'] == 'unknown']
    print(f"{project['slug']}: {len(image):,} bytes, scanned in {report.get('seconds', '?')} s")
    print('kinds:', ', '.join(f'{k} {v:,}' for k, v in sorted(report['kinds'].items(), key=lambda kv: -kv[1])))
    print(f'unknown: {sum(rows[i]["size"] for i in unknown):,} bytes in {len(unknown)} regions')
    groups = collections.Counter()
    for i in unknown:
        groups[(rows[i - 1]['kind'] if i else None, rows[i + 1]['kind'] if i + 1 < len(rows) else None,
                rows[i]['size'] if rows[i]['size'] <= 16 else '>16')] += 1
    print('\ngroups (before, after, size): count')
    for key, count in groups.most_common(15):
        print(f'  {key}: {count}')
    print(f'\nlargest {args.top}:')
    for i in sorted(unknown, key=lambda i: -rows[i]['size'])[:args.top]:
        print(describe(rows[i], image, rows, i))
    for text in args.at:
        offset = int(text, 0)
        for i, row in enumerate(rows):
            if row['start'] <= offset < row['end']:
                print('\n' + describe(row, image, rows, i))
                for e in row['evidence']:
                    print('  evidence:', {k: v for k, v in e.items() if k not in ('preview_settings', 'textures', 'meshes', 'samples', 'entries')})


if __name__ == '__main__':
    main()
