"""Share the match library as one file, between your computers or with other people.

The local library (match_library.py) keeps only fingerprints and references: its C stays in the projects that
matched it, so a library copied to another computer finds nothing it can use. A shared file carries what a
function needs to be tried elsewhere: the verified C, its header, the compiler profile, the names and the
fingerprint. It carries no ROM, object bytes, addresses or file paths.

Receiving a file never grants a match. Its C is kept apart (`shared_texts`) and offered as one more donor, so every
trial compiles it with the destination's own compiler and passes the destination's own byte or object judge, as a
donor game's C does. A bad or hostile file can only waste a compile.

Format: gzip of JSON lines. The first line is the header ({"format", "version", ...}); each other line is one
verified function of one game.
"""
import gzip
import hashlib
import json
import logging
import time
from pathlib import Path

from ..network import NetworkError
from .match_library import encoded, packed_text

log = logging.getLogger(__name__)
FORMAT = 'decompdecomp-match-library'
VERSION = 1
SUFFIX = '.decomplib'
BATCH = 256
MAX_TEXT = 1_000_000  # one function's C or header; anything larger is not a function
FIELDS = ('arch', 'big', 'fingerprint', 'size', 'source', 'header', 'compiler', 'game', 'game_name', 'name',
          'mode', 'print', 'symbols', 'seen')


def entry(item) -> dict:
    return {key: item[key] for key in FIELDS}


def _local_entries(lib, log_):
    """Every verified match of every project on this computer, read like the archive does (narrow, batched)."""
    from ..function_rows import selected
    net = lib.net
    skipped = []
    catalog = net.store.all('SELECT id FROM projects ORDER BY id')
    for number, row in enumerate(catalog, 1):
        store = net.project_store(row['id'])
        proj = store.one('SELECT * FROM projects WHERE id=?', row['id'])
        if proj is None:
            continue
        rows = store.all("SELECT id,name FROM functions WHERE project_id=? AND status='matched'", proj['id'])
        for start in range(0, len(rows), BATCH):
            if log_:
                log_.check_cancel()
                log_.progress({'phase': 'Reading verified matches', 'game': proj['name'], 'game_index': number,
                               'games_total': len(catalog), 'done': start, 'total': len(rows)})
            ids = [r['id'] for r in rows[start:start + BATCH]]
            marks = ','.join('?' for _ in ids)
            try:
                with net.progress.view():
                    inputs = lib._inputs(proj)
                    functions = {r['id']: r for r in selected(
                        store, proj['id'], ids, matched_only=True,
                        columns=('id', 'name', 'unit', 'vram', 'rom_offset', 'size', 'matched_source', 'matched_at', 'meta'))}
                    proofs = {r['function_id']: r for r in store.all(
                        f'SELECT function_id,source,header,details FROM verified_matches WHERE function_id IN ({marks})',
                        *ids)} if inputs['proofs'] else {}
                    items = [lib._snapshot(proj, i, inputs=inputs, fn=functions[i], proof=proofs.get(i))
                             for i in ids if i in functions]
            except (NetworkError, OSError, ValueError) as error:
                skipped.append(f"{proj['name']}: {error}")
                break
            for item in items:
                if item:
                    yield entry(item)
    if skipped:
        yield {'skipped': skipped}


def _imported_entries(lib):
    """What earlier files brought, so a file can be passed on."""
    with lib.connect() as db:
        rows = db.execute("""SELECT f.arch,f.big,f.fingerprint,f.size,
              library_text(ss.hash,ss.text) source,library_text(sh.hash,sh.text) header,s.compiler,
              g.id game,g.name game_name,o.name,o.mode,library_text(tp.hash,tp.text) print,
              library_text(ty.hash,ty.text) symbols,o.seen
            FROM occurrences o JOIN solutions s ON s.id=o.solution_id JOIN functions f ON f.id=s.function_id
            JOIN games g ON g.id=o.game_id JOIN shared_texts ss ON ss.hash=s.source
            JOIN shared_texts sh ON sh.hash=s.header JOIN texts tp ON tp.hash=o.print
            JOIN texts ty ON ty.hash=o.symbols""").fetchall()
        for row in rows:
            yield dict(row)


def export_bundle(lib, path, log_=None) -> dict:
    """Write the file at `path`; `entries` counts functions, `skipped` lists projects that could not be read."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + '.part')
    seen, count, skipped = set(), 0, []
    try:
        with gzip.open(part, 'wt', encoding='utf-8', compresslevel=6) as out:
            out.write(encoded({'format': FORMAT, 'version': VERSION, 'created': time.time()}) + '\n')
            def sources():
                yield from _local_entries(lib, log_)
                yield from _imported_entries(lib)
            for item in sources():
                if 'skipped' in item:
                    skipped.extend(item['skipped'])
                    continue
                key = hashlib.sha256(encoded([item[k] for k in ('arch', 'big', 'fingerprint', 'size', 'source',
                                                                   'header', 'compiler', 'game', 'name')]).encode()).digest()
                if key in seen:
                    continue
                seen.add(key)
                out.write(encoded(item) + '\n')
                count += 1
        part.replace(path)
    finally:
        part.unlink(missing_ok=True)
    if log_:
        log_.progress({'phase': 'Library file written', 'done': count, 'total': count})
    return {'file': path.name, 'entries': count, 'bytes': path.stat().st_size, 'skipped': skipped}


def _text(value, limit=MAX_TEXT):
    if not isinstance(value, str) or len(value) > limit:
        raise ValueError('not text')
    return value


def clean(raw) -> dict:
    """One line of a file as a library row, or ValueError: a file from anyone is checked before it is stored."""
    from ..rom.symbols import Symbol
    from .twins import Print
    if not isinstance(raw, dict):
        raise ValueError('not an object')
    item = {key: raw[key] for key in FIELDS}
    for key in ('arch', 'fingerprint', 'game', 'game_name', 'name'):
        _text(item[key], 500)
    for key in ('source', 'header'):
        _text(item[key])
    if item['mode'] not in ('rom', 'fork') or item['big'] not in (0, 1) or not item['arch'] or not item['source']:
        raise ValueError('unknown mode or byte order')
    if not isinstance(item['size'], int) or isinstance(item['size'], bool) or not 0 < item['size'] < 10_000_000:
        raise ValueError('bad size')
    if not isinstance(item['seen'], (int, float)) or isinstance(item['seen'], bool):
        raise ValueError('bad time')
    if not isinstance(json.loads(_text(item['compiler'], 10_000)), dict):
        raise ValueError('bad compiler')
    Print(**json.loads(_text(item['print'], MAX_TEXT)))
    symbols = json.loads(_text(item['symbols'], MAX_TEXT))
    if not isinstance(symbols, list):
        raise ValueError('bad symbols')
    for symbol in symbols:
        Symbol(**symbol)
    # Re-encode so the stored text is canonical whatever spacing the sender used.
    item['compiler'] = encoded(json.loads(item['compiler']))
    item['print'] = encoded(json.loads(item['print']))
    item['symbols'] = encoded(symbols)
    return {**item, 'slug': '', 'location': {}}


def _store(lib, batch):
    lib.write(batch)
    texts = {}
    for item in batch:
        for kind in ('source', 'header'):
            texts[hashlib.sha256(item[kind].encode()).hexdigest()] = item[kind]
    with lib.connect(write=True) as db:
        db.executemany('INSERT OR IGNORE INTO shared_texts VALUES(?,?)',
                       [(key, packed_text(text)) for key, text in texts.items()])


def import_bundle(lib, path, log_=None) -> dict:
    path = Path(path)
    batch, added, rejected, total = [], 0, 0, 0
    def occurrences():
        with lib.connect() as db:
            return db.execute('SELECT COUNT(*) n FROM occurrences').fetchone()['n']
    before = occurrences()
    try:
        with gzip.open(path, 'rt', encoding='utf-8') as lines:
            try:
                header = json.loads(lines.readline() or 'null')
            except ValueError:
                header = None
            if not isinstance(header, dict) or header.get('format') != FORMAT:
                raise NetworkError('That is not a decompdecomp match library file. Choose a file made by "Export library".')
            if not isinstance(header.get('version'), int) or header['version'] > VERSION:
                raise NetworkError('That library file was made by a newer decompdecomp. Update decompdecomp, then import it again.')
            for number, line in enumerate(lines, 1):
                if log_ and number % 64 == 0:
                    log_.check_cancel()
                    log_.progress({'phase': 'Reading library file', 'done': number})
                try:
                    batch.append(clean(json.loads(line)))
                except (ValueError, TypeError, KeyError):
                    rejected += 1
                    continue
                total += 1
                if len(batch) >= BATCH:
                    _store(lib, batch)
                    batch = []
            if batch:
                _store(lib, batch)
    except (OSError, EOFError, gzip.BadGzipFile) as error:
        raise NetworkError(f'Could not read that library file ({error}). Choose a file made by "Export library".') from error
    added = occurrences() - before
    if log_:
        log_.progress({'phase': 'Library file imported', 'done': total, 'total': total})
    return {'entries': total, 'new': added, 'rejected': rejected}


def shared_candidates(lib, processor, big, fingerprint, size, exclude, limit) -> list:
    """Donors that came from a file: same shape as a snapshot of a local match, with no project behind them."""
    with lib.connect() as db:
        rows = db.execute("""SELECT f.arch,f.big,f.fingerprint,f.size,
              library_text(ss.hash,ss.text) source,library_text(sh.hash,sh.text) header,s.compiler,
              g.id game,g.name game_name,o.name,o.mode,library_text(tp.hash,tp.text) print,
              library_text(ty.hash,ty.text) symbols,o.seen
            FROM functions f JOIN solutions s ON s.function_id=f.id JOIN occurrences o ON o.solution_id=s.id
            JOIN games g ON g.id=o.game_id JOIN shared_texts ss ON ss.hash=s.source
            JOIN shared_texts sh ON sh.hash=s.header JOIN texts tp ON tp.hash=o.print JOIN texts ty ON ty.hash=o.symbols
            WHERE f.arch=? AND f.big=? AND f.fingerprint=? AND f.size=?
            AND g.id NOT IN (SELECT value FROM json_each(?)) ORDER BY o.seen DESC LIMIT ?""",
                          (processor, int(big), fingerprint, size, encoded(list(exclude)), limit)).fetchall()
    return [{**dict(row), 'id': None, 'game': row['game_name'], 'source_slug': '', 'slug': '', 'location': {}}
            for row in rows]
