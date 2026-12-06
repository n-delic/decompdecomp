"""When the Rust judge and the app's judge both scored a candidate, and whether they agreed (docs/RUST_MIGRATION_PLAN.md).

The Rust deep search (`gateway/src/deep_judge.rs`) hands the app's judge every candidate that could be kept, and the app judges a
match a Rust search reports again (`rust_permuter._rejudge`). Both answers are already there; this keeps them, so the Rust judge's
agreement can be measured per console before it becomes the default, and each disagreement can become a test case for it.

One JSON line per comparison in `<home>/.decomp/judge-parity.jsonl`, appended by whichever process judged (the app, a deep judge
worker). An agreement keeps no source; a disagreement keeps the candidate's C so it can be judged again by hand. The file is
rotated to `.1` past `MAX_BYTES`, so it never grows without end.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import threading
import time
from collections import Counter
from pathlib import Path

log = logging.getLogger('decompdecomp')
NAME = 'judge-parity.jsonl'
MAX_BYTES = 16 * 1024 * 1024
DISAGREEMENTS_SHOWN = 500
_lock = threading.Lock()


def path(net) -> Path:
    return Path(net.store.path).parent / NAME


def record(net, *, slug, function, native, app, source='', origin='deep', platform=None, profile=None) -> None:
    """Keep one comparison: `native` is the Rust judge's score (0: exact), `app` the app's judge's (None: it did not compile).
    Never raises: losing a parity line must never stop a search."""
    try:
        if platform is None:
            try:
                platform = (net.project_row(slug) or {})['platform']
            except Exception:  # noqa: BLE001 - the console is a label, not a reason to drop the line
                platform = None
        agree = native == app
        line = {'at': round(time.time(), 1), 'origin': origin, 'project': slug, 'function': function, 'platform': platform,
                'profile': profile, 'native': native, 'app': app, 'agree': agree,
                'source_sha256': hashlib.sha256(source.encode()).hexdigest() if source else None}
        if not agree:
            line['source'] = source
        target = path(net)
        text = json.dumps(line) + '\n'
        with _lock:
            try:
                if target.stat().st_size > MAX_BYTES:
                    os.replace(target, target.with_name(NAME + '.1'))
            except FileNotFoundError:
                pass
            with open(target, 'a', encoding='utf-8') as out:  # one write of one line: appends from other processes never interleave
                out.write(text)
        if not agree:
            log.warning('judge parity: Rust judge scored %s in %s %s, the app\'s judge %s', native, slug, function, app)
    except Exception:  # noqa: BLE001
        log.debug('could not record a judge comparison', exc_info=True)


def _lines(target: Path):
    for name in (target.with_name(NAME + '.1'), target):
        try:
            with open(name, encoding='utf-8') as source:
                for text in source:
                    try:
                        yield json.loads(text)
                    except ValueError:
                        continue
        except FileNotFoundError:
            continue


def report(net) -> dict:
    """Agreement in total and per console, and the latest disagreements (newest first), for the Settings card and its drawer."""
    total, agreed = Counter(), Counter()
    disagreements = []
    for line in _lines(path(net)):
        console = line.get('platform') or 'unknown'
        total[console] += 1
        if line.get('agree'):
            agreed[console] += 1
        else:
            disagreements.append({key: line.get(key) for key in
                                  ('at', 'origin', 'project', 'function', 'platform', 'profile', 'native', 'app', 'source')})
    disagreements.reverse()
    return {'compared': sum(total.values()), 'agreed': sum(agreed.values()),
            'consoles': [{'platform': name, 'compared': total[name], 'agreed': agreed[name]} for name in sorted(total)],
            'disagreements': disagreements[:DISAGREEMENTS_SHOWN], 'disagreement_count': len(disagreements)}
