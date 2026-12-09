"""Native Rust screening for ROM-mode agent compile tools (`compile_variants`, `try_local_repairs`,
`compile_family`, `score_permutations`, and `prove_chain`).

Routes multi-candidate agent compiles through the shared `rust-deep-lanes` process (`judge_batch`), so
candidates get `prelude.i`, `direct_steps`, `cc1 | as`, in-process `sn64`, `context_trim`, multi-candidate
batch compilation, and parallel worker threads instead of spawning `py-judge` / `decomp judge-worker`
one-by-one.

Only winning/improving/exact candidates — plus any candidate that fails to compile (so the agent still
receives exact compiler stderr diagnostics) or is declined by the native judge — are handed to the
authoritative Python judge (`_compile` / `Network._record`), preserving 100% exact MCP tool output,
`last_diff`, claims, attempt history, and room support.

`DECOMP_RUST_AGENT_JUDGE=off` (or `0`/`false`/`no`, or `DECOMP_RUST_JUDGE=off`) falls back cleanly to Python."""
from __future__ import annotations

import contextlib
import logging
import os
import shutil
import time

log = logging.getLogger('decompdecomp')


def enabled() -> bool:
    """Whether native Rust screening for agent compile tools is enabled (default on)."""
    from . import rust_permuter
    if os.environ.get('DECOMP_RUST_AGENT_JUDGE', '').strip().lower() in rust_permuter.DISABLED:
        return False
    if os.environ.get('DECOMP_RUST_JUDGE', '').strip().lower() in rust_permuter.DISABLED:
        return False
    return True


def _eligible_project(net, proj) -> bool:
    if proj is None:
        return False
    if not callable(getattr(net, 'fork_slug', None)) or not callable(getattr(net, 'is_rom', None)):
        return False
    from . import deep_judge_plan
    slug = proj['slug']
    if net.fork_slug(slug) or not net.is_rom(proj):
        return False
    if slug in getattr(net, 'links', ()) and not deep_judge_plan.room_judge_enabled():
        return False
    return True


def _prepare_server_and_plan(net, proj, fn):
    if not enabled() or not _eligible_project(net, proj):
        return None
    from . import deep_judge_plan, rust_permuter
    server = rust_permuter.judge_server(rust_permuter.program())
    if server is None:
        return None
    try:
        prepared = deep_judge_plan.prepare(net, proj['slug'], fn['name'])
    except Exception:  # noqa: BLE001 - screening is an optimisation: without a plan the app judges
        log.exception('No native agent judge plan for %s', fn['name'])
        return None
    if prepared is None:
        return None
    plan, stage = prepared
    return server, plan, stage


class Session:
    """Warm native `rust-deep-lanes` judge plan for one ROM-mode function during an agent tool call."""

    def __init__(self, server, plan: str, stage: str, fn):
        self.server = server
        self.plan = plan
        self.stage = stage
        self.fn = fn
        self._closed = False

    def score_batch(self, sources: list[str], *, detail: bool = False, workers: int | None = None,
                    timeout: float = 120.0) -> list[dict | None] | None:
        if not sources:
            return []
        if self._closed:
            return None
        from . import deep_throughput
        from .function_names import canonical_source

        payload = []
        for idx, src in enumerate(sources):
            job: dict = {'id': idx, 'plan': self.plan, 'source': canonical_source(self.fn, src)}
            if detail:
                job['detail'] = True
            payload.append(job)
        width = workers if workers is not None else max(1, min(8, len(payload), deep_throughput.width(False, 0)))
        try:
            results = self.server.judge_batch(payload, workers=width, timeout=max(1.0, float(timeout)))
        except Exception:  # noqa: BLE001 - fall back to Python on any RPC failure
            log.exception('Native agent judge_batch failed for %s', self.fn['name'])
            return None
        if results is None:
            return None
        by_id = {reply.get('id'): reply for reply in results if isinstance(reply, dict)}
        return [by_id.get(idx) for idx in range(len(sources))]

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        with contextlib.suppress(Exception):
            self.server.judge_evict([self.plan])
        shutil.rmtree(self.stage, ignore_errors=True)

    def __enter__(self) -> Session:
        return self

    def __exit__(self, *_) -> None:
        self.close()


@contextlib.contextmanager
def session(net, proj, fn):
    """Yield a warm `Session` for `(proj, fn)`, or `None` when disabled/ineligible/unavailable.

    Always evicts the plan from `rust-deep-lanes` and removes the ephemeral `stage` directory on exit.
    """
    ready = _prepare_server_and_plan(net, proj, fn)
    if ready is None:
        yield None
        return
    server, plan, stage = ready
    active = Session(server, plan, stage, fn)
    try:
        yield active
    finally:
        active.close()


def can_screen_variants(net, agent, proj, fn) -> bool:
    """Whether `agent_tokens.variants` may pre-screen candidates natively before calling `_compile`."""
    if not enabled() or not _eligible_project(net, proj):
        return False
    if fn['status'] != 'open':
        return False
    try:
        store = net.project_store(fn['project_id'])
        if not store.one('SELECT 1 FROM claims WHERE function_id=? AND agent_id=?', fn['id'], agent.id):
            return False
        net.check_attempt_limit(agent, fn)
        stall = net.stall_status(fn['id'], agent.id)
        if stall['no_better'] >= stall['after']:
            return False
    except Exception:  # noqa: BLE001 - let the normal _compile path surface claim/limit errors
        return False
    return True


def select_for_python(replies: list[dict | None], *, base_score: int | None, saved_best: int | None) -> set[int]:
    """Return 0-based indices of candidates that must run through the authoritative Python `_compile`.

    Includes:
      - Any candidate that failed, was rejected, was declined, or had link problems (preserves exact compiler stderr
        and link diagnostics).
      - The first exact match (if any).
      - Otherwise, the single best improving candidate (strictly beating `base_score` or `saved_best`, or when
        either is `None`).
    """
    must_compile: set[int] = set()
    first_exact: int | None = None
    best_improving: tuple[int, int] | None = None  # (score, idx)
    for idx, reply in enumerate(replies):
        if not isinstance(reply, dict) or reply.get('result') != 'scored' or not isinstance(reply.get('score'), int):
            must_compile.add(idx)
            continue
        if reply.get('problems'):
            must_compile.add(idx)
            continue
        if reply.get('exact'):
            if first_exact is None:
                first_exact = idx
            continue
        score = max(1, reply['score'])
        improves_base = base_score is None or score < base_score
        improves_best = saved_best is None or score < saved_best
        if improves_base or improves_best:
            if best_improving is None or score < best_improving[0]:
                best_improving = (score, idx)
    if first_exact is not None:
        must_compile.add(first_exact)
    elif best_improving is not None:
        must_compile.add(best_improving[1])
    return must_compile


def screen_variants(net, agent, proj, fn, sources: list[str], *, timeout: float = 60.0,
                    workers: int | None = None) -> list[dict | None] | None:
    """Batch-screen `agent_tokens.variants` candidates with `detail=True` so non-improving misses carry full diff rows."""
    if not sources or not can_screen_variants(net, agent, proj, fn):
        return None
    with session(net, proj, fn) as native:
        if native is None:
            return None
        return native.score_batch(sources, detail=True, workers=workers, timeout=timeout)


class BatchScorer:
    """Scores batches via a warm `Session` with lazy `JudgePool` fallback for declines, RPC failures, or error lookup."""

    def __init__(self, native: Session, slug: str, fn, toolchain: str, flags: list[str],
                 check, deadline: float, *, pool_workers: int = 2):
        self.native = native
        self.slug = slug
        self.fn = fn
        self.toolchain = toolchain
        self.flags = flags
        self.check = check
        self.deadline = deadline
        self.pool_workers = pool_workers
        self._pool = None
        self._native_failed = False

    def _get_pool(self):
        if self._pool is None:
            from . import judge_pool
            self._pool = judge_pool.JudgePool(self.slug, self.fn, self.toolchain, self.flags, size=self.pool_workers)
        return self._pool

    @property
    def errors(self) -> list[str]:
        return list(self._pool.errors) if self._pool is not None else []

    def score_many(self, sources: list[str]) -> list[int | None]:
        if not sources:
            return []
        if self._native_failed:
            return self._get_pool().judge_many(sources, check=self.check, chunk=self.pool_workers * 4)
        remaining = max(1.0, self.deadline - time.monotonic())
        replies = self.native.score_batch(sources, detail=False, timeout=remaining)
        if replies is None:
            self._native_failed = True
            return self._get_pool().judge_many(sources, check=self.check, chunk=self.pool_workers * 4)
        declined_positions: list[tuple[int, str]] = []
        chunk_scores: list[int | None] = []
        for local_idx, (src, reply) in enumerate(zip(sources, replies)):
            kind = reply.get('result') if isinstance(reply, dict) else None
            if kind == 'scored' and isinstance(reply.get('score'), int):
                chunk_scores.append(0 if reply.get('exact') else max(1, reply['score']))
            elif kind in ('failed', 'rejected'):
                chunk_scores.append(None)
            else:
                chunk_scores.append(None)
                declined_positions.append((local_idx, src))
        if declined_positions:
            p = self._get_pool()
            fallback_scores = p.judge_many([src for _, src in declined_positions],
                                           chunk=max(1, len(declined_positions)))
            for (local_idx, _), fb_score in zip(declined_positions, fallback_scores):
                chunk_scores[local_idx] = fb_score
        return chunk_scores

    def ensure_error(self, source: str) -> None:
        if self.errors:
            return
        try:
            self.check()
        except TimeoutError:
            return
        self._get_pool().judge(source)

    def close(self) -> None:
        if self._pool is not None:
            self._pool.close()
            self._pool = None

    def __enter__(self) -> BatchScorer:
        return self

    def __exit__(self, *_) -> None:
        self.close()


def score_sources(native: Session, slug: str, fn, toolchain: str, flags: list[str], sources: list[str],
                  check, deadline: float, *, chunk: int = 32, pool_workers: int = 2) -> tuple[list[int | None], list[str]]:
    """Score `sources` in chunks via `native.score_batch(..., detail=False)`, honoring `check()` between chunks.

    Lazily opens `judge_pool.JudgePool` ONLY if a candidate is declined, the native RPC fails, or all candidates
    fail to compile and the caller needs `First error:` diagnostics.
    """
    scores: list[int | None] = []
    with BatchScorer(native, slug, fn, toolchain, flags, check, deadline, pool_workers=pool_workers) as scorer:
        for at in range(0, len(sources), chunk):
            try:
                check()
            except TimeoutError:
                break
            scores.extend(scorer.score_many(sources[at:at + chunk]))
        if scores and not any(s is not None for s in scores):
            scorer.ensure_error(sources[0])
        return scores, scorer.errors
