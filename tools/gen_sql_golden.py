#!/usr/bin/env python3
"""Golden data for the gateway's copies of the app's SQL functions (gateway/src/sql_functions.rs).

The app registers Python functions on its connections (payload_storage.register) and its schema's triggers call them. The gateway
registers its own equivalents on the connections it writes with; this records what the APP's functions answer, and what the app's real
triggers do to a `reuse_trials` row with them, so the gateway's tests can hold its copies to the same answers:

    python tools/gen_sql_golden.py            # rewrites tests/golden/sql_functions.json and reuse_trials_schema.sql
    python tools/gen_sql_golden.py --check    # exits 1 when they are out of date (tests/test_gateway_sql_functions.py runs this)
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
import tempfile
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GOLDEN = ROOT / 'tests' / 'golden'
sys.path.insert(0, str(ROOT / 'src'))

# the tables the gateway writes that carry triggers calling the app's functions, and what those triggers write to
SCHEMA_TABLES = ('reuse_trials', 'text_payloads', 'payload_links', 'payload_sizes')
BIG = 'x' * 600  # past the 512 bytes where the app moves text into text_payloads


def encode(value):
    if value is None:
        return {'t': 'null'}
    if isinstance(value, bytes):
        return {'t': 'blob', 'v': value.hex()}
    if isinstance(value, int):
        return {'t': 'int', 'v': value}
    if isinstance(value, float):
        return {'t': 'real', 'v': value}
    return {'t': 'text', 'v': value}


def app_connection():
    from decompnet import payload_storage
    connection = sqlite3.connect(':memory:')
    connection.create_function('unhex', 1, lambda value: bytes.fromhex(value) if value is not None else None, deterministic=True)
    connection.create_function('payload_digest', 1, payload_storage.digest, deterministic=True)
    connection.create_function('payload_pack', 1, payload_storage.pack, deterministic=True)
    return connection


def function_cases():
    connection = app_connection()
    inputs = {
        'payload_digest': [None, '', 'abc', 'héllo ✓', BIG, b'ab', 5, 1.5],
        'payload_pack': [None, '', 'abc', 'héllo ✓', BIG, b'ab', 5, 1.5],
        'unhex': [None, '', '00ff', '00FF', ' 00', '00 ff', '0 0 f f', 'abc', 'zz', '0f\n0f', b'0f', 3],
    }
    cases = []
    for name, values in inputs.items():
        for value in values:
            case = {'fn': name, 'arg': encode(value)}
            try:
                result = connection.execute(f'SELECT {name}(?)', (value,)).fetchone()[0]
            except sqlite3.OperationalError:
                case['error'] = True
            else:
                if name == 'payload_pack':  # compressed bytes differ between zlib builds: what matters is what they inflate to
                    case['inflates_to'] = zlib.decompress(result).decode() if result is not None else None
                else:
                    case['result'] = encode(result)
            cases.append(case)
    return cases


def schema_sql():
    from decompnet.app.engine import RomNetwork
    folder = Path(tempfile.mkdtemp())
    net = RomNetwork(folder / 'db.sqlite', folder)
    marks = ','.join('?' * len(SCHEMA_TABLES))
    rows = net.store.all(f"SELECT type,name,sql FROM sqlite_master WHERE tbl_name IN ({marks}) AND sql IS NOT NULL "
                         "ORDER BY CASE type WHEN 'table' THEN 0 WHEN 'index' THEN 1 ELSE 2 END, name", *SCHEMA_TABLES)
    return ';\n'.join(row['sql'] for row in rows) + ';\n'


def trigger_case(schema):
    """What the app's own triggers do to a reuse_trials row of 600 bytes of feedback, with the app's functions."""
    connection = app_connection()
    connection.executescript(schema)
    connection.execute("INSERT INTO reuse_trials(function_id,signature,outcome,reason,feedback) VALUES(1,'sig','miss','r',?)", (BIG,))
    feedback = connection.execute('SELECT feedback FROM reuse_trials').fetchone()[0]
    payloads = [{'hash': hash_, 'text': zlib.decompress(payload).decode(), 'raw_bytes': raw}
                for hash_, payload, raw in connection.execute('SELECT hash,payload,raw_bytes FROM text_payloads')]
    return {'feedback_in': BIG, 'feedback_stored_hex': feedback.hex() if isinstance(feedback, bytes) else None, 'payloads': payloads}


def build():
    schema = schema_sql()
    cases = {'functions': function_cases(), 'trigger': trigger_case(schema), 'registered': ['payload_digest', 'payload_pack', 'unhex']}
    return json.dumps(cases, indent=1, sort_keys=True) + '\n', schema


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args()
    data, schema = build()
    targets = {GOLDEN / 'sql_functions.json': data, GOLDEN / 'reuse_trials_schema.sql': schema}
    if args.check:
        stale = [path.name for path, text in targets.items() if not path.exists() or path.read_text() != text]
        if stale:
            print('out of date: ' + ', '.join(stale) + ' (run tools/gen_sql_golden.py)')
            sys.exit(1)
        return
    for path, text in targets.items():
        path.write_text(text)
        print('wrote', path.relative_to(ROOT))


if __name__ == '__main__':
    main()
