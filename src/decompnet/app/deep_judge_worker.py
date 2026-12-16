"""The judge of the Rust `deep-permute` process (gateway/src/deep_permute.rs): candidates in, scores out, recorded as the Deep Permuter records them.

The Rust process owns the search loop (what to try next, budgets, Stop, parallelism); judging stays here, on the app's own code, so that
a candidate's attempt, the function's best and a match are written exactly as `deep_permuter.Search` writes them: this calls
`Search._score`, the call its own loop makes for every candidate (compile under the function's settings and profile, link, compare,
record the improvement, remember the miss for the next search). Nothing is judged a second way.

Protocol, JSON lines on stdin/stdout, one request at a time:
  in   {"id": N, "source": "<C>"[, "family": "<repair family>"]}
                                              out  {"id": N, "score": int|null, "matched": bool[, "error": str][, "fatal": str]}
  in   {"cmd": "records", "items": [...], "bases": {sha256: C}}
                                              out  {"cmd": "records", "written": N[, "error": str]}   (deep_records.py: the rows a
                                              natively judged candidate leaves, written in bulk, as `_score` would have)
  in   {"cmd": "parity", "source": C, "native": int, "app": int|null}
                                              no reply: the Rust judge's score beside this one's, kept by judge_parity.py
  in   {"cmd": "shutdown"}                    ends after the request it is on (stdin closing does too)
`score` null: it did not compile. `fatal`: the function can no longer be searched (it is not open any more); the Rust side ends with it.

    python -m decompnet.app.deep_judge_worker --db <decomp.db> --workspace <home> --slug <project> --function <name>
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
from contextlib import nullcontext
from pathlib import Path

log = logging.getLogger('decompdecomp')
NO_BEST = 10**9  # a function with no score yet: any compile beats it


def serve(judge, source=None, sink=None) -> None:
    """Answer requests from `source` (lines) on `sink` until a shutdown, the end of input, or a fatal answer.

    The advisory counts a candidate leaves (`trial_bookkeeping`) are batched for the whole run and written when it ends, as the
    Deep Permuter's own search does, instead of one transaction per candidate."""
    import inspect

    from . import trial_bookkeeping
    try:  # a judge that does not take the candidate's family (a test's, a plain function) is called as before
        parameters = inspect.signature(judge).parameters
        families = 'family' in parameters or any(p.kind is inspect.Parameter.VAR_KEYWORD for p in parameters.values())
    except (TypeError, ValueError):
        families = False
    source = sys.stdin if source is None else source
    sink = sys.stdout if sink is None else sink
    with trial_bookkeeping.scope():
        try:
            for line in source:
                try:
                    message = json.loads(line)
                except ValueError:
                    continue
                if message.get('cmd') == 'shutdown':
                    break
                if message.get('cmd') == 'records':
                    reply = {'cmd': 'records', 'written': 0}
                    try:
                        reply['written'] = judge.records(message.get('items') or [], message.get('bases') or {})
                    except Exception as error:  # noqa: BLE001 - lost advisory rows never end a search
                        log.exception('deep judge: writing %d records failed', len(message.get('items') or []))
                        reply['error'] = f'{type(error).__name__}: {error}'
                    sink.write(json.dumps(reply) + '\n')
                    sink.flush()
                    continue
                if message.get('cmd') == 'parity':  # no reply: the Rust side never waits for one (judge_parity.py)
                    if hasattr(judge, 'parity'):
                        judge.parity(message.get('source') or '', message.get('native'), message.get('app'))
                    continue
                if 'id' not in message:
                    continue
                reply = {'id': message['id'], 'score': None, 'matched': False}
                try:
                    reply.update(judge(message.get('source') or '', family=message['family']) if families and message.get('family')
                                 else judge(message.get('source') or ''))
                except Exception as error:  # noqa: BLE001 - one candidate's failure is its answer, never the end of the search
                    log.exception('deep judge: candidate %s failed', message['id'])
                    reply['error'] = f'{type(error).__name__}: {error}'
                sink.write(json.dumps(reply) + '\n')
                sink.flush()
                if reply.get('fatal'):
                    break
        finally:
            if hasattr(judge, 'close'):
                judge.close()


def attach_room(net, slug, client=None):
    """Give this judge process the project's link to the room host, without its sync threads (the app's own link keeps those): the
    Search's `_score` then takes the room path it takes in the app, `deep_room.submit` for an exact candidate (the host verifies it on
    its own ROM) and `deep_room.best` for an improvement (queued in the project, sent now, retried by the app's link when the host
    is away). Failing to attach is an error, never a silent local-only search: a room member's work must reach the host."""
    from ..network import NetworkError
    info = json.loads(net.project_row(slug, sync=False)['config']).get('link') or {}
    if not all(info.get(key) for key in ('url', 'room', 'token', 'member')):
        raise NetworkError(f'{slug} is searched as a room project, but its saved link to the host is incomplete.')
    net._open_link(slug, info, client=client, start=False)


# How a `fatal` answer says the search reached its end (deep_permuter.SearchLimit) rather than failed: rust_permuter._result.
SEARCH_LIMIT = 'search limit: '


class NetJudge:
    """One function's judge on the app's engine. The engine, the Search and the agent are the ones the Deep Permuter's worker makes."""

    @classmethod
    def open(cls, db_path, workspace, slug, name, shared_history=False, room=False):
        from .engine import RomNetwork
        net = RomNetwork(db_path, Path(workspace))
        if room:
            attach_room(net, slug)
        return cls(net, slug, name, shared_history)

    def __init__(self, net, slug, name, shared_history=False):
        from . import deep_permuter
        self.shared_history = shared_history  # the Rust process writes the records too: see `__call__`
        self.net = net
        self.slug, self.name = slug, name
        self.proj = self.net.project_row(slug)
        fn = self.net._function(name, slug)
        self.fork = self.net.fork_slug(slug)
        self.agent, _ = self._agent(f'permuter-{fn["id"]}')

        class Quiet:
            def __call__(self, text):
                log.info('deep judge %s: %s', name, text)

            def progress(self, value):
                pass

            def check_cancel(self):
                pass
        # The Rust process owns the time and variant budgets: this Search never ends on its own.
        self.search = deep_permuter.Search(self.net, 24 * 60, NO_BEST, Quiet(), fn)
        self.search.best = self.search.starting_score = fn['best_score']
        self.search.baseline_measured = True
        # The profiles compiler detection found for this function: each candidate is scored under them as well as its own
        # settings, as the Python search does (deep_profiles.selected). rust_permuter keeps the native judge off for them.
        if not self.fork and self.proj is not None:
            from ..project import compiler_for
            from . import profile_detection
            if found := profile_detection.suggested(self.net, self.proj, fn):
                own = profile_detection._profile(compiler_for(self.net.cfg(self.proj), fn['vram'], fn))
                self.search.compiler_profiles = found + [own]

    def parity(self, source, native, app):
        from . import judge_parity
        judge_parity.record(self.net, slug=self.slug, function=self.name, native=native, app=app, source=source,
                            platform=self.proj['platform'] if self.proj else None)

    def _agent(self, name):
        """The permuter's local agent. The Rust process starts one judge per worker at once, and each asks for the same name: the
        second registration finds it taken, and then the name exists to be found."""
        from ..network import NetworkError
        try:
            return self.net.local_agent(name)
        except NetworkError:
            return self.net.local_agent(name)

    def __call__(self, source: str, family: str | None = None) -> dict:
        from ..network import NetworkError
        from ..repair_feedback import trial
        from .deep_permuter import SearchLimit
        fn = self.net._function(self.name, self.slug)
        if fn['status'] != 'open':
            return {'fatal': f'{self.name} is {fn["status"]}, not open any more'}
        best = fn['best_score'] if fn['best_score'] is not None else NO_BEST
        # When the Rust process writes the function's records itself (gateway/src/deep_records.rs, `--shared-history`), the output history
        # this process kept in memory (`search_evidence._HISTORY`, loaded once and written back whole) is stale after any of its writes:
        # forget it before a candidate and write what the candidate leaves at once, so the two writers never overwrite each other.
        # (Only then: with every candidate judged here, one transaction each would cost what batching saves.)
        from . import search_evidence, trial_bookkeeping
        store = self.net.project_store(fn['project_id'])
        if self.shared_history:
            search_evidence.forget_history(store, fn['id'])
        try:
            # The family the engine proposed it under, as the Deep Permuter's own search names a candidate's: what the trial is
            # counted under (experiment_evidence) and what the saved output history says made it.
            # The saved best itself (the engine's first candidate, the baseline) is measured, not tried: with a family the app's
            # `measured` calls a candidate equal to its base "no edit" and never compiles it, and the engine needs its score.
            with trial({'kind': 'deep local repair', 'family': family}) if family and source != fn['best_source'] else nullcontext():
                score = self.search._score(self.agent, self.proj, fn, source, best, self.fork)
        except NetworkError as error:
            return {'error': str(error)}
        except SearchLimit as error:
            # The search is over, not this candidate: most often an exact source/compiler pair that waits for the user's
            # approval (deep_profiles.probe). Handled as a candidate's failure, it was logged as a crash and the Rust search
            # went on through its whole budget over a match waiting on the project page; `fatal` ends it, and
            # rust_permuter._result gives its words as the search's result, as the Python search's own does.
            return {'fatal': SEARCH_LIMIT + str(error)}
        finally:
            if self.shared_history:
                trial_bookkeeping.flush(store)
                search_evidence.forget_history(store, fn['id'])
        return {'score': score, 'matched': score == 0}

    def records(self, items: list, bases: dict) -> int:
        """Write what the native judge measured (deep_records.py)."""
        from . import deep_records
        return deep_records.write(self.net, self.proj, self.net._function(self.name, self.slug), items, bases)

    def close(self) -> None:
        """Break references held by this per-function judge so its Search/Permuter state is freed promptly."""
        search = getattr(self, 'search', None)
        if search is not None:
            search.log = None
            search.net = None
            search.record_improvement = None
        self.search = None
        self.net = None
        self.proj = None


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog='deep_judge_worker')
    parser.add_argument('--db', required=True)
    parser.add_argument('--workspace', required=True)
    parser.add_argument('--slug', required=True)
    parser.add_argument('--function', required=True)
    parser.add_argument('--room', action='store_true', help='the project is linked to a room: open its link to the host (no sync threads)')
    parser.add_argument('--shared-history', action='store_true', help='the Rust process writes the function\'s records as well')
    args = parser.parse_args(argv)
    logging.basicConfig(stream=sys.stderr, level=logging.INFO)
    stdout, sys.stdout = sys.stdout, sys.stderr  # whatever else prints stays out of the protocol
    serve(NetJudge.open(args.db, args.workspace, args.slug, args.function, args.shared_history, args.room), sys.stdin, stdout)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
