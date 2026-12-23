"""A `switch` that lost every case label: a wrong program that can outrank every right one.

The first m2c drafts of an N64 project came out with each arm directly under `switch (v) {`, no `case K:` above it.
IDO removes arms nothing reaches, so that C compiles short and scores lower than the complete program: such a best
stayed saved through 72 attempts and hundreds of Deep Permuter trials (10109 against 19755, 470 with the labels
back). So it is never made a function's best, never searched from, and the function is drafted again.
"""
from __future__ import annotations

import re

_SKIP = re.compile(r"/\*.*?\*/|//[^\n]*|\"(?:\\.|[^\"\\\n])*\"|'(?:\\.|[^'\\\n])*'", re.S)
_SWITCH = re.compile(r"\bswitch\s*\(")
_LABEL = re.compile(r"\b(?:case|default)\b|(?:^|[;{}])\s*(?!(?:public|private|protected)\b)[A-Za-z_]\w*\s*:(?!:)")


def _closing(text: str, start: int, pair: str) -> int:
    depth = 0
    for i in range(start, len(text)):
        if text[i] == pair[0]:
            depth += 1
        elif text[i] == pair[1]:
            depth -= 1
            if not depth:
                return i
    return -1


def lost_labels(source: str | None) -> bool:
    """Whether some `switch (...) {` of the source holds statements and no case, default or label at all."""
    if not source or 'switch' not in source:
        return False
    text = _SKIP.sub(' ', source)
    for match in _SWITCH.finditer(text):
        end = _closing(text, match.end() - 1, '()')
        brace = text.find('{', end + 1)
        if end < 0 or brace < 0 or text[end + 1:brace].strip():
            continue
        close = _closing(text, brace, '{}')
        body = text[brace + 1:close] if close > brace else ''
        if body.strip() and not _LABEL.search(body):
            return True
    return False


def retire(net, proj_id: int, function_id: int) -> bool:
    """Put aside an open function's saved best if it lost its case labels (its attempts keep the text)."""
    store = net.project_store(proj_id)
    row = store.one("SELECT best_source FROM functions WHERE id=? AND status='open'", function_id)
    if not row or not lost_labels(row['best_source']):
        return False
    with store.tx() as db:
        return bool(db.execute("UPDATE functions SET best_source=NULL, best_score=NULL, best_agent_id=NULL "
                               "WHERE id=? AND status='open' AND best_source=?",
                               (function_id, row['best_source'])).rowcount)
