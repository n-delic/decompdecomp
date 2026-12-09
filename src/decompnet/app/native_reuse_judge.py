"""Native Rust screening for cross-game and local matched-source reuse passes (`similar_matches`, `partial_reuse`,
and `free_candidates`).

Routes donor C screening compiles through the shared `rust-deep-lanes` process (`judge_batch` / `judge_score` with a
warm `deep_judge_plan`), so donor trials against ROM-mode open functions get `prelude.i`, `direct_steps`, `cc1 | as`,
in-process `sn64`, `context_trim`, multi-candidate batch compilation, and parallel worker threads instead of compiling
one by one through Python `compiler.build` + `desktop-judge`.

Only exact matches (`score == 0`), the winning improving candidate (`score < best_score`), any candidate that needs
compiled-body feedback (e.g. close misses for follow-up repairs), and any candidate declined by the native judge are
handed to the authoritative Python `attempt` / `try_quietly` / `Network._record` path so all match/reuse bookkeeping,
rooms, `reuse_trials`, and side effects stay identical.

Compiled non-improving misses and compile failures answered cleanly by Rust are recorded directly in `reuse_trials`
(preserving exact skip/dedup semantics) without calling Python `compiler.build` or `desktop-judge`.

`DECOMP_RUST_REUSE_JUDGE=off` (or `0`/`false`/`no`, or `DECOMP_RUST_JUDGE=off`) falls back cleanly to Python."""
from __future__ import annotations

import contextlib
import logging
import os
import shutil

log = logging.getLogger('decompdecomp')


def enabled() -> bool:
    """Whether native Rust screening for reuse passes is enabled (default on)."""
    from . import rust_permuter
    if os.environ.get('DECOMP_RUST_REUSE_JUDGE', '').strip().lower() in rust_permuter.DISABLED:
        return False
    if os.environ.get('DECOMP_RUST_JUDGE', '').strip().lower() in rust_permuter.DISABLED:
        return False
    return True


def eligible_project(net, proj) -> bool:
    """Whether `proj` is a ROM-mode project eligible for native `deep_judge_plan` screening."""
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


def _prepare_server_and_plan(net, proj, fn, *, profile: dict | None = None):
    if not enabled() or not eligible_project(net, proj):
        return None
    from . import deep_judge_plan, rust_permuter
    server = rust_permuter.judge_server(rust_permuter.program())
    if server is None:
        return None
    try:
        prepared = deep_judge_plan.prepare(net, proj['slug'], fn['name'], profile=profile)
    except Exception:  # noqa: BLE001 - screening is an optimisation: without a plan the app judges
        log.exception('No native reuse judge plan for %s', fn['name'])
        return None
    if prepared is None:
        return None
    plan, stage = prepared
    return server, plan, stage


class Session:
    """Warm native `rust-deep-lanes` judge plan for one ROM-mode function during reuse screening."""

    def __init__(self, server, plan: str, stage, fn):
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
            log.exception('Native reuse judge_batch failed for %s', self.fn['name'])
            return None
        if results is None:
            return None
        by_id = {reply.get('id'): reply for reply in results if isinstance(reply, dict)}
        return [by_id.get(idx) for idx in range(len(sources))]

    def score_one(self, source: str, *, detail: bool = False, timeout: float = 120.0) -> dict | None:
        if self._closed:
            return None
        from .function_names import canonical_source
        try:
            return self.server.judge_score(
                self.plan,
                canonical_source(self.fn, source),
                detail=detail,
                timeout=max(1.0, float(timeout)),
            )
        except Exception:  # noqa: BLE001 - fall back to Python on any RPC failure
            log.exception('Native reuse judge_score failed for %s', self.fn['name'])
            return None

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


class LazySession:
    """Opens a `Session` on first use and always evicts/cleans up in `__exit__`."""

    def __init__(self, net, proj, fn, *, profile: dict | None = None):
        self._net = net
        self._proj = proj
        self._fn = fn
        self._profile = profile
        self._attempted = False
        self._session: Session | None = None

    def get(self) -> Session | None:
        if not self._attempted:
            self._attempted = True
            ready = _prepare_server_and_plan(self._net, self._proj, self._fn, profile=self._profile)
            if ready is not None:
                self._session = Session(*ready, self._fn)
        return self._session

    def close(self) -> None:
        if self._session is not None:
            self._session.close()
            self._session = None

    def __enter__(self) -> LazySession:
        return self

    def __exit__(self, *_) -> None:
        self.close()


@contextlib.contextmanager
def session(net, proj, fn, *, profile: dict | None = None):
    """Yield a warm `Session` for `(proj, fn)`, or `None` when disabled/ineligible/unavailable.

    Always evicts the plan from `rust-deep-lanes` and removes the ephemeral `stage` directory on exit.
    """
    ready = _prepare_server_and_plan(net, proj, fn, profile=profile)
    if ready is None:
        yield None
        return
    active = Session(*ready, fn)
    try:
        yield active
    finally:
        active.close()


def classify_reply(reply: dict | None) -> tuple[str, int | None]:
    """Classify one native judge reply into `('exact', 0) | ('scored', score) | ('failed', None) | ('declined', None)`."""
    if not isinstance(reply, dict):
        return 'declined', None
    kind = reply.get('result')
    if kind == 'scored' and isinstance(reply.get('score'), int):
        if reply.get('problems'):
            return 'declined', None
        if reply.get('exact'):
            return 'exact', 0
        return 'scored', max(1, reply['score'])
    if kind in ('failed', 'rejected'):
        return 'failed', None
    return 'declined', None


def select_for_python(replies: list[dict | None], *, best_score: int | None, exact_only: bool = False,
                      close_threshold: int | None = None) -> set[int]:
    """Return 0-based indices of screened candidates that must run through the authoritative Python judge.

    Includes:
      - Every declined/error/link-problem candidate.
      - The first exact match (`score == 0`), if any.
      - Unless `exact_only=True` or an exact match was found: the single best improving non-exact candidate
        (`best_score is None or score < best_score`).
      - When `close_threshold is not None`: any compiled candidate with `score <= close_threshold` (so follow-up
        repairs that inspect compiled bytes/relocs still receive full Python feedback).
    """
    must_python: set[int] = set()
    first_exact: int | None = None
    best_improving: tuple[int, int] | None = None  # (score, idx)
    for idx, reply in enumerate(replies):
        status, score = classify_reply(reply)
        if status == 'declined':
            must_python.add(idx)
        elif status == 'exact':
            if first_exact is None:
                first_exact = idx
        elif status == 'scored' and score is not None:
            if close_threshold is not None and score <= close_threshold:
                must_python.add(idx)
            if not exact_only and (best_score is None or score < best_score):
                if best_improving is None or score < best_improving[0]:
                    best_improving = (score, idx)
    if first_exact is not None:
        must_python.add(first_exact)
    elif best_improving is not None:
        must_python.add(best_improving[1])
    return must_python
