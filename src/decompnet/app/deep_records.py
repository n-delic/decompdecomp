"""The records a candidate judged natively leaves behind, written in bulk.

`Search._score` does more than score. For every fresh candidate scored under a repair family (`experiment_evidence.measured`) it
counts the trial in `repair_input_effects` (attempted, no edit, same output, worse, failed, improved: what `factors` reads to
spend less on a family that only repeats itself), and for every miss that compiled it keeps the candidate's measured output in the
function's saved output history (`search_evidence._remember_fingerprint`: what `repeated_hint` tells agents). The Rust deep-permute
process judges most candidates natively and never calls `_score` for them, so those rows used to be lost; it now sends one batch of
what it judged to the app's judge process (`deep_judge_worker.py`, the `records` command), and this module writes them with the
same functions, inside one `trial_bookkeeping` scope, so a batch is one transaction through the project's writer.

The one difference is the output fingerprint. The app's own (`experiment_evidence.output`) hashes the unlinked object's code and
relocations as Python prints them; the native judge has the linked code and relocations only, so it fingerprints those (`rs1:`
then a SHA-256). Fingerprints are only ever compared for equality ("this candidate produced what that one did"), so within the
natively judged candidates nothing changes; a native fingerprint never equals one the app wrote, so an app-judged improvement and a
native sibling with the same output are not recognised as the same. That is the whole of the difference: tests/test_deep_records.py
compares the rows both ways.
"""
import hashlib
import logging

from .. import repair_feedback
from . import experiment_evidence, search_evidence, trial_bookkeeping

log = logging.getLogger('decompdecomp')
KIND = 'deep local repair'


def write(net, proj, fn, items, bases=None):
    """Write `items` ({source, family, base, score, baseline, output, prior, elapsed_ms}) as `Search._score` would have, and return
    how many. `bases`: {sha256: text} of the sources the candidates were measured against; a base that is not given is the
    function's saved best source, which is what the Deep Permuter measures against unless a caller names another."""
    if not items:
        return 0
    bases = dict(bases or {})
    current = net.project_store(fn['project_id']).one('SELECT * FROM functions WHERE id=?', fn['id']) or fn
    fallback = fn['best_source'] or ''
    written = 0
    with trial_bookkeeping.scope():
        context = experiment_evidence.build_scope(net, proj, current)
        for item in items:
            family = item.get('family') or ''  # no family: `measured` keeps the output history only, and counts nothing
            source = item['source']
            base_hash = item.get('base') or hashlib.sha256(fallback.encode()).hexdigest()
            digest = hashlib.sha256(source.encode()).hexdigest()
            if digest == base_hash:
                continue  # the base is measured, not tried: no search counts it (the engine's baseline is this)
            before = bases.get(base_hash, fallback)
            score = item.get('score')
            key = hashlib.sha256((context + base_hash).encode()).hexdigest()
            with repair_feedback.trial({'kind': KIND, 'family': family or None}):
                if score is not None and score > 0 and item.get('output'):
                    search_evidence._remember_fingerprint(net, current, context, digest,
                                                          {'output': item['output'], 'family': family or 'manual'})
                if family:
                    experiment_evidence.record(
                        net, fn, key, family, before, source, item.get('baseline', 10**9), score, item.get('prior'),
                        item.get('output'), item.get('elapsed_ms') or 0)
            written += 1
    return written
