"""The judge of the Rust `deep-permute` process (gateway/src/deep_permute.rs): candidates in, scores out, recorded as the Deep Permuter records them.

The Rust process owns the search loop (what to try next, budgets, Stop, parallelism); judging stays here, on the app's own code, so that
a candidate's attempt, the function's best and a match are written exactly as `deep_permuter.Search` writes them: this calls
`Search._score`, the call its own loop makes for every candidate (compile under the function's settings and profile, link, compare,
record the improvement, remember the miss for the next search). Nothing is judged a second way.

Protocol, JSON lines on stdin/stdout, one request at a time:
  in   {"id": N, "source": "<C>"}            out  {"id": N, "score": int|null, "matched": bool[, "error": str][, "fatal": str]}
  in   {"cmd": "shutdown"}                    ends after the request it is on (stdin closing does too)
`score` null: it did not compile. `fatal`: the function can no longer be searched (it is not open any more); the Rust side ends with it.

    python -m decompnet.app.deep_judge_worker --db <decomp.db> --workspace <home> --slug <project> --function <name>
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

log = logging.getLogger('decompdecomp')
NO_BEST = 10**9  # a function with no score yet: any compile beats it


def serve(judge, source=None, sink=None) -> None:
    """Answer requests from `source` (lines) on `sink` until a shutdown, the end of input, or a fatal answer."""
    source = sys.stdin if source is None else source
    sink = sys.stdout if sink is None else sink
    for line in source:
        try:
            message = json.loads(line)
        except ValueError:
            continue
        if message.get('cmd') == 'shutdown':
            break
        if 'id' not in message:
            continue
        reply = {'id': message['id'], 'score': None, 'matched': False}
        try:
            reply.update(judge(message.get('source') or ''))
        except Exception as error:  # noqa: BLE001 - one candidate's failure is its answer, never the end of the search
            log.exception('deep judge: candidate %s failed', message['id'])
            reply['error'] = f'{type(error).__name__}: {error}'
        sink.write(json.dumps(reply) + '\n')
        sink.flush()
        if reply.get('fatal'):
            break


class NetJudge:
    """One function's judge on the app's engine. The engine, the Search and the agent are the ones the Deep Permuter's worker makes."""

    @classmethod
    def open(cls, db_path, workspace, slug, name):
        from .engine import RomNetwork
        return cls(RomNetwork(db_path, Path(workspace)), slug, name)

    def __init__(self, net, slug, name):
        from . import deep_permuter
        self.net = net
        self.slug, self.name = slug, name
        self.proj = self.net.project_row(slug)
        fn = self.net._function(name, slug)
        self.fork = self.net.fork_slug(slug)
        self.agent, _ = self.net.local_agent(f'permuter-{fn["id"]}')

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

    def __call__(self, source: str) -> dict:
        from ..network import NetworkError
        fn = self.net._function(self.name, self.slug)
        if fn['status'] != 'open':
            return {'fatal': f'{self.name} is {fn["status"]}, not open any more'}
        best = fn['best_score'] if fn['best_score'] is not None else NO_BEST
        try:
            score = self.search._score(self.agent, self.proj, fn, source, best, self.fork)
        except NetworkError as error:
            return {'error': str(error)}
        return {'score': score, 'matched': score == 0}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog='deep_judge_worker')
    parser.add_argument('--db', required=True)
    parser.add_argument('--workspace', required=True)
    parser.add_argument('--slug', required=True)
    parser.add_argument('--function', required=True)
    args = parser.parse_args(argv)
    logging.basicConfig(stream=sys.stderr, level=logging.INFO)
    stdout, sys.stdout = sys.stdout, sys.stderr  # whatever else prints stays out of the protocol
    serve(NetJudge.open(args.db, args.workspace, args.slug, args.function), sys.stdin, stdout)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
