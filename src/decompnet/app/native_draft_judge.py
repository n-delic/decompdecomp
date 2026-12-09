"""Native Rust screening for `machine-drafts` (`_autopilot_one_work`) and `drafts-under-other-profiles` (`profile_drafts`).

Routes batch screening compiles through the shared `rust-deep-lanes` process (`judge_batch` / `native_profile_judge`),
so draft candidates get `prelude.i`, `direct_steps`, `cc1 | as`, in-process `sn64`, `context_trim`, and zero-allocation
`score_bytes` across worker threads instead of compiling one by one through Python `_compile` + `desktop-judge`.

Only the winning candidate (first exact match, or best improving non-exact score) — plus any candidate declined by the
native judge — is handed to the app's authoritative Python judge so `Network._record` and all side effects (matches,
saves, twins, diff rows, events) stay identical.

`DECOMP_RUST_DRAFT_JUDGE=off` (or `0`/`false`/`no`, or `DECOMP_RUST_JUDGE=off`) falls back cleanly to Python."""
from __future__ import annotations

import contextlib
import hashlib
import logging
import os
import shutil

log = logging.getLogger('decompdecomp')


def enabled() -> bool:
    """Whether native Rust draft screening is enabled (default on)."""
    from . import rust_permuter
    if os.environ.get('DECOMP_RUST_DRAFT_JUDGE', '').strip().lower() in rust_permuter.DISABLED:
        return False
    if os.environ.get('DECOMP_RUST_JUDGE', '').strip().lower() in rust_permuter.DISABLED:
        return False
    return True


def _aggregate(candidates: list[tuple[str, str]], replies: list[dict | None]) -> dict:
    exact = None
    best = None
    declined: list[tuple[str, str]] = []
    failed: list[tuple[str, str]] = []
    scored_count = 0
    for (family, source), reply in zip(candidates, replies):
        if reply is None:
            declined.append((family, source))
            continue
        kind = reply.get('result')
        if kind == 'scored' and isinstance(reply.get('score'), int):
            scored_count += 1
            if reply.get('exact'):
                if exact is None:
                    exact = (family, source)
            else:
                score = max(1, reply['score'])
                if best is None or score < best[2]:
                    best = (family, source, score)
        elif kind in ('failed', 'rejected'):
            failed.append((family, source))
        else:
            declined.append((family, source))
    return {
        'exact': exact,
        'best': best,
        'declined': declined,
        'failed': failed,
        'scored_count': scored_count,
        'trials': len(candidates),
    }


def _prepare_server_and_plan(net, proj, fn):
    if not enabled():
        return None
    from . import deep_judge_plan, rust_permuter
    slug = proj['slug']
    if net.fork_slug(slug) or not net.is_rom(proj):
        return None
    if slug in getattr(net, 'links', ()) and not deep_judge_plan.room_judge_enabled():
        return None

    server = rust_permuter.judge_server(rust_permuter.program())
    if server is None:
        return None
    try:
        prepared = deep_judge_plan.prepare(net, slug, fn['name'])
    except Exception:  # noqa: BLE001 - screening is an optimisation: without a plan the app judges
        log.exception('No native draft plan for %s', fn['name'])
        return None
    if prepared is None:
        return None
    plan, stage = prepared
    return server, plan, stage


def screen(net, proj, fn, candidates: list[tuple[str, str]], *, workers: int | None = None) -> dict | None:
    """Batch-screen `[(family, source), ...]` for `fn` through `rust_permuter.judge_server().judge_batch`.

    Returns `None` when native screening is disabled, unavailable, or the function is ineligible (caller falls back to
    the Python compile/judge loop). Otherwise returns:
      - `exact`: `(family, source)` of the first candidate proved exact, or `None`
      - `best`: `(family, source, score)` of the lowest-scoring non-exact candidate (first in order on ties), or `None`
      - `declined`: `[(family, source), ...]` declined by the native judge (must be judged by Python)
      - `failed`: `[(family, source), ...]` that failed to compile or were rejected
      - `scored_count`: number of candidates that compiled, linked and scored
      - `trials`: number of candidates sent to the batch
    """
    if not candidates:
        return None
    ready = _prepare_server_and_plan(net, proj, fn)
    if ready is None:
        return None
    server, plan, stage = ready
    from . import deep_throughput
    from .function_names import canonical_source

    try:
        payload = [
            {'id': idx, 'plan': plan, 'source': canonical_source(fn, source)}
            for idx, (_family, source) in enumerate(candidates)
        ]
        width = workers if workers is not None else max(1, min(8, len(payload), deep_throughput.width(False, 0)))
        results = server.judge_batch(payload, workers=width)
    except Exception:  # noqa: BLE001 - fall back to Python on any RPC failure
        log.exception('Native draft batch failed for %s', fn['name'])
        return None
    finally:
        with contextlib.suppress(Exception):
            server.judge_evict([plan])
        shutil.rmtree(stage, ignore_errors=True)

    if results is None:
        return None
    by_id = {reply.get('id'): reply for reply in results if isinstance(reply, dict)}
    return _aggregate(candidates, [by_id.get(idx) for idx in range(len(candidates))])


def screen_stream(net, proj, fn, stream, *, workers: int | None = None) -> tuple[dict | None, list[tuple[str, str]], set[str]]:
    """Screen a lazy `(family, source)` candidate stream through `rust_permuter.judge_server()`.

    Checks the first candidate (`raw_m2c`) via `judge_score` before consuming optional repair candidates: if the first
    candidate is already exact, the rest of `stream` is never generated. Otherwise consumes the remaining deduplicated
    candidates and batch-scores them in one `judge_batch` call reusing the same warm plan.

    Returns `(None, pulled, seen)` without consuming the rest of `stream` when native screening is disabled, unavailable,
    or fails (caller iterates `chain(pulled, stream)` lazily through Python as before).
    """
    ready = _prepare_server_and_plan(net, proj, fn)
    if ready is None:
        return None, [], set()
    server, plan, stage = ready
    from . import deep_throughput
    from .function_names import canonical_source

    pulled: list[tuple[str, str]] = []
    seen: set[str] = set()
    try:
        first = None
        for family, source in stream:
            if source in seen:
                continue
            seen.add(source)
            first = (family, source)
            pulled.append(first)
            break
        if first is None:
            return _aggregate([], []), [], seen
        first_reply = server.judge_score(plan, canonical_source(fn, first[1]))
        if first_reply is None:
            return None, pulled, set()
        if first_reply.get('result') == 'scored' and first_reply.get('exact'):
            return _aggregate([first], [first_reply]), pulled, seen
        rest: list[tuple[str, str]] = []
        for family, source in stream:
            if source in seen:
                continue
            seen.add(source)
            rest.append((family, source))
            pulled.append((family, source))
        if not rest:
            return _aggregate([first], [first_reply]), pulled, seen
        payload = [
            {'id': idx, 'plan': plan, 'source': canonical_source(fn, source)}
            for idx, (_family, source) in enumerate(rest)
        ]
        width = workers if workers is not None else max(1, min(8, len(payload), deep_throughput.width(False, 0)))
        results = server.judge_batch(payload, workers=width)
        if results is None:
            return None, pulled, set()
        by_id = {reply.get('id'): reply for reply in results if isinstance(reply, dict)}
        replies = [first_reply] + [by_id.get(idx) for idx in range(len(rest))]
        return _aggregate(pulled, replies), pulled, seen
    except Exception:  # noqa: BLE001 - fall back to Python on any RPC failure
        log.exception('Native draft stream screening failed for %s', fn['name'])
        return None, pulled, set()
    finally:
        with contextlib.suppress(Exception):
            server.judge_evict([plan])
        shutil.rmtree(stage, ignore_errors=True)


@contextlib.contextmanager
def profile_session(net, proj, fn):
    """Open a `native_profile_judge.session` for `drafts-under-other-profiles` when enabled and eligible."""
    if not enabled():
        yield None
        return
    if not callable(getattr(net, 'project_row', None)) or not callable(getattr(net, 'is_rom', None)):
        yield None
        return
    from . import deep_judge_plan, native_profile_judge, rust_permuter
    slug = proj['slug']
    if net.fork_slug(slug) or not net.is_rom(proj):
        yield None
        return
    if slug in getattr(net, 'links', ()) and not deep_judge_plan.room_judge_enabled():
        yield None
        return
    exe = native_profile_judge.wanted(net, slug)
    if exe is not None:
        with native_profile_judge.session(net, slug, fn['name']) as scorer:
            yield scorer
        return
    if (os.environ.get('DECOMP_RUST_PROFILE_JUDGE', '').strip().lower() not in rust_permuter.DISABLED
            and rust_permuter.judge_server(rust_permuter.program()) is not None):
        scorer = native_profile_judge.Scorer(net, slug, fn['name'], rust_permuter.program() or '')
        token = native_profile_judge._CURRENT.set(scorer)
        try:
            yield scorer
        finally:
            native_profile_judge._CURRENT.reset(token)
            scorer.close()
        return
    yield None


def prefetch_profiles(net, proj, fn, profiles: list[dict], sources: list[str]) -> None:
    """Batch-prefetch uncached `(profile, adapted_source)` pairs into the open `native_profile_judge` session."""
    from . import agent_tokens, deep_cache, ido_compat, native_profile_judge
    scorer = native_profile_judge._CURRENT.get()
    if scorer is None or scorer.net is not net or not profiles or not sources:
        return
    pairs: list[tuple[dict, str]] = []
    keys: list[str] = []
    entries: list[tuple[str, dict, str]] = []
    try:
        store = net.project_store(proj['id'])
        for profile in profiles:
            tc = profile['toolchain']
            for source in sources:
                adapted = ido_compat.adapted(tc, source)
                scope = agent_tokens.target_scope(net, {**dict(fn), 'best_source': adapted}, '')
                cache_key = 'deep-profile-v1:' + hashlib.sha256(repr((scope, adapted, profile)).encode()).hexdigest()
                keys.append(cache_key)
                entries.append((cache_key, profile, adapted))
        cached = deep_cache.for_store(store).get(fn['id'], keys)
        for cache_key, profile, adapted in entries:
            hit = cached.get(cache_key)
            if hit and hit[0] in ('miss', 'compile_failed'):
                continue
            pairs.append((profile, adapted))
    except Exception:  # noqa: BLE001 - cache lookup is an optimisation; prefetch all pairs if it fails
        pairs = [(profile, ido_compat.adapted(profile['toolchain'], source)) for profile in profiles for source in sources]
    if pairs:
        native_profile_judge.prefetch(net, fn, pairs)
