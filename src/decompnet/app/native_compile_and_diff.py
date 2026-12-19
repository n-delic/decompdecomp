"""An agent's `compile_and_diff` (and `compile_patch`) of a ROM-mode function, scored by the gateway's native judge
when the candidate is a miss that doesn't improve the function.

Agents spent most of their time waiting on these calls (520 slow calls in an hour on one home, 25-37 s each), and every
one compiled, linked, scored and mapped its differences to C lines in the app's process. The shared `rust-deep-lanes`
process (`judge_score`, the plan `deep_judge_plan.prepare` makes: 1-5 ms, and about 7 ms to judge a 755-instruction
function) answers the same score and difference rows without the app's interpreter.

Only a candidate the native judge scores as a plain miss is answered here: it compiles, links without problems, is not
exact, and scores no better than the function's best (and not the same source this agent already compiled, which the
app answers as a repeat). Everything else goes to the app's judge exactly as before: a match, an improvement (the app
owns the match bookkeeping, the best attempt and the room), a compile error (its messages), a link problem, a decline.
The attempt is recorded through `Network._record` with the rows, like any other, so move-on counts, history and repair
evidence are the same.

What a natively scored miss doesn't show: the compiler's warnings and the C line of each difference (both need the app's
own compile), and the "same object" repeat (keyed by the object's bytes). The reply says so in one line.

Only calls inside `scope()` (an agent's tool call, `tools._compile`) are screened: the app's own attempts (autopilot,
polishing, rechecks) always use its judge. `DECOMP_RUST_COMPILE_AND_DIFF=off` (or `0`/`false`/`no`), and the switches
`native_agent_judge.enabled()` reads (`DECOMP_RUST_AGENT_JUDGE`, `DECOMP_RUST_JUDGE`), turn it off."""
from __future__ import annotations

import contextlib
import hashlib
import logging
import os
from contextvars import ContextVar

log = logging.getLogger('decompdecomp')

_SCOPE: ContextVar[bool] = ContextVar('native_compile_and_diff', default=False)
NOTE = ('(Scored by the native judge: compiler warnings and the C lines of each difference are shown for compiles '
        'that improve or match; last_diff shows every row.)')


def enabled() -> bool:
    from . import native_agent_judge, rust_permuter
    if os.environ.get('DECOMP_RUST_COMPILE_AND_DIFF', '').strip().lower() in rust_permuter.DISABLED:
        return False
    return native_agent_judge.enabled()


@contextlib.contextmanager
def scope():
    """An agent's compile tool call: its misses may be scored natively."""
    token = _SCOPE.set(True)
    try:
        yield
    finally:
        _SCOPE.reset(token)


def _already_compiled(store, fn, agent, source) -> bool:
    digest = hashlib.sha256(source.encode()).hexdigest()
    return store.one('SELECT 1 FROM main.attempts WHERE function_id=? AND agent_id=? AND '
                     'COALESCE(source_digest,source_hash)=? LIMIT 1', fn['id'], agent.id, digest) is not None


def _plain_miss(reply, best) -> bool:
    if not isinstance(reply, dict) or reply.get('result') != 'scored' or reply.get('exact'):
        return False
    score, rows = reply.get('score'), reply.get('rows')
    if not isinstance(score, int) or score <= 0 or reply.get('problems') or not rows:
        return False
    if all(isinstance(row, (list, tuple)) and row and row[0] == ' ' for row in rows):
        return False  # every instruction reads the same: the app explains which encoding differs
    return best is not None and score >= best


def attempt(net, agent, fn, proj, ctx, source) -> dict | None:
    """The attempt's result when the native judge answers it as a plain miss (recorded), else None (the app judges)."""
    if not _SCOPE.get() or not enabled() or fn['status'] != 'open' or fn['best_score'] is None:
        return None
    from . import native_agent_judge
    if not native_agent_judge._eligible_project(net, proj):
        return None
    store = net.project_store(fn['project_id'])
    try:
        if _already_compiled(store, fn, agent, source):
            return None  # the app's judge answers a repeat without counting it
    except Exception:  # noqa: BLE001 - an older database without the digest column: let the app judge
        return None
    try:
        with native_agent_judge.session(net, proj, fn) as native:
            if native is None:
                return None
            replies = native.score_batch([source], detail=True, workers=1, timeout=60.0)
    except Exception:  # noqa: BLE001 - screening is an optimisation: the app's judge answers
        log.exception('Native compile_and_diff screening failed for %s', fn['name'])
        return None
    reply = replies[0] if replies else None
    current = store.one('SELECT best_score,status FROM functions WHERE id=?', fn['id'])
    if current is None or current['status'] != 'open' or not _plain_miss(reply, current['best_score']):
        return None
    return _record(net, agent, fn, proj, ctx, source, reply, current['best_score'])


def _record(net, agent, fn, proj, ctx, source, reply, best) -> dict:
    from .. import scoring
    from ..network import Network
    from .callee_frame_evidence import messages as callee_writes

    rows = [tuple(row) for row in reply['rows']]
    targets = sum(1 for row in rows if row[1])
    d = scoring.DiffResult(score=reply['score'], max_score=max(1, targets) * scoring.PENALTY_INSERTION, rows=rows,
                           bytes_match=False)
    cfg, invocation = Network._invocation(proj, fn)
    settings = {'compiler': cfg['compiler'], 'effective_command': list(invocation.cmd), 'language': 'unknown',
                'settings_source': 'native judge plan'}
    store = net.project_store(fn['project_id'])
    last = store.one("SELECT score FROM attempts WHERE function_id=? AND agent_id=? AND score IS NOT NULL "
                     "ORDER BY id DESC LIMIT 1", fn['id'], agent.id)
    net._record(fn, agent, d.score, source, ctx['version'], effective_settings=settings, mismatch_rows=d.rows)
    net.keep_diff(agent.id, fn['id'], d.rows)
    best = store.one('SELECT best_score FROM functions WHERE id=?', fn['id'])['best_score']
    head = (f"score {d.score} ({scoring.percent_text(d.percent)} match) — best so far {best}. "
            f"Target {targets} insns, yours {len([r for r in d.rows if r[2]])}.")
    head += net._what_changed(d, last['score'] if last else None, best)
    head += ''.join('\n' + message for message in callee_writes(net, proj, fn, d.rows))
    # (above the diff: agent_tokens.feedback keeps the text before its legend and renders the rows itself)
    text = f"{head}\n{NOTE}\n{d.render()}"
    text += net.same_score_and_seen_note(fn['id'], agent.id, d.score, source, project_id=fn['project_id'])
    text += net.stall_note(fn['id'], agent.id, project_id=fn['project_id'])
    return {'text': text, 'score': d.score, 'matched': False, 'exact': False, 'new_match': False, 'adopted': False,
            'checks': {}, 'native': True,
            # (the linked code's fingerprint, not the object's: search output history keeps function fingerprints only)
            'compiled_output': {'fingerprint': reply.get('output'), 'granularity': 'linked'}}
