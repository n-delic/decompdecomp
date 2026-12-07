"""The deep permuter's pre-search profile checks, scored by the gateway's native judge when the Rust search takes the function.

Before a function reaches the Rust search child, `deep_permuter._run(prepass_only=True)` tries the saved C under other compiler
profiles (deep_profile_sweep), the per-function profile probe and its -O levels (profile_probe) and the climb under a closer
profile (profile_climb). Each of those compiles was judged by the app's judge in the Python lane: the link and the score ran in
Python, and a pass of a dozen lanes spent 40-70% CPU each on them while only a few Rust searches ran.

While a `session` is open, `score` asks `decomp-mcp-gateway deep-judge-score --plan-per-line` instead: one plan per compiler
profile (deep_judge_plan.prepare with that profile, the invocation `_judge_with` builds), compiled, linked and scored in Rust.
Only a miss is taken from it. Anything else (an exact result, a compile failure, a rejected or declined source, a profile the
plan cannot describe, a broken child) returns None and the caller judges with the app's judge exactly as before, so an exact
pair is still found, rechecked and applied by the app's judge path, and every record the checks write is the same.

`prefetch` is the same scoring for a whole list of pairs at once: the sweep, the probe and the climb know the (profile, source) pairs a loop
is about to ask for one at a time, and `deep-judge-batch` (gateway/src/deep_judge.rs) judges them on its own worker threads instead of
one compile after another; `score` then answers from what was judged ahead, with the same rule (only a miss is taken).

`detailed` is the same miss with the judge's difference rows and link problems (`"detail": true`, gateways that print `--detail` in their
usage): the compiler preflight (matching_preflight) reads both to pick its next profiles, and took them from a Python compile and score
of every probe in each lane before.

`DECOMP_RUST_PROFILE_JUDGE=off` keeps the app's judge for them."""
import contextlib
import json
import logging
import os
import queue
import shutil
import subprocess
import threading
from contextvars import ContextVar

from ..hostenv import NO_WINDOW

log = logging.getLogger('decompdecomp')

FLAG = '--plan-per-line'
BATCH = 'deep-judge-batch'
REPLY_SECONDS = 120.0  # the plan's own compile timeout ends a compile far sooner; this only ends a child that stopped answering
_CURRENT = ContextVar('native_profile_judge', default=None)
_PROBED = {}


def supported(exe):
    """Whether this gateway's `deep-judge-score` takes a plan per line (older builds do not: the app judges the checks)."""
    key = str(exe)
    if key not in _PROBED:
        try:
            reply = subprocess.run([key, 'deep-judge-score', '--help'], capture_output=True, text=True, timeout=3.0,
                                   check=False, creationflags=NO_WINDOW)
            _PROBED[key] = reply.returncode == 0 and FLAG in (reply.stdout + reply.stderr)
        except (OSError, subprocess.SubprocessError):
            _PROBED[key] = False
    return _PROBED[key]


def detail_supported(exe):
    """Whether this gateway's `deep-judge-score` answers a miss's rows and link problems (`--detail` in its usage)."""
    key = str(exe) + '#detail'
    if key not in _PROBED:
        try:
            reply = subprocess.run([str(exe), 'deep-judge-score', '--help'], capture_output=True, text=True, timeout=3.0,
                                   check=False, creationflags=NO_WINDOW)
            _PROBED[key] = reply.returncode == 0 and '--detail' in (reply.stdout + reply.stderr)
        except (OSError, subprocess.SubprocessError):
            _PROBED[key] = False
    return _PROBED[key]


def batch_supported(exe):
    """Whether this gateway has `deep-judge-batch` (older builds do not: the checks are scored one by one, or by the app)."""
    key = str(exe) + '#batch'
    if key not in _PROBED:
        try:
            reply = subprocess.run([str(exe), BATCH, '--help'], capture_output=True, text=True, timeout=3.0, check=False,
                                   creationflags=NO_WINDOW)
            _PROBED[key] = reply.returncode == 0 and BATCH in reply.stdout
        except (OSError, subprocess.SubprocessError):
            _PROBED[key] = False
    return _PROBED[key]


def _key(profile):
    return profile['toolchain'], tuple(profile['flags'])


class Scorer:
    """One function turn's native scorer: a child started on first use, a plan per profile, removed on close."""

    def __init__(self, net, slug, name, exe):
        self.net, self.slug, self.name, self.exe = net, slug, name, exe
        self.plans = {}  # profile key -> plan path, or None when the app's judge must judge it
        self.stages = []
        self.process = None
        self._lanes_server = None
        self.replies = queue.Queue()
        self.lock = threading.Lock()
        self.broken = False
        self.scored = 0
        self.ahead = {}  # (profile key, source) -> the miss score the gateway judged ahead (`prefetch`)

    def _lanes(self):
        from . import rust_permuter
        server = rust_permuter.judge_server(self.exe)
        if server is not None:
            self._lanes_server = server
        return server

    def _plan(self, profile):
        key = _key(profile)
        if key not in self.plans:
            from . import deep_judge_plan
            try:
                prepared = deep_judge_plan.prepare(self.net, self.slug, self.name, profile)
            except Exception:  # noqa: BLE001 - a plan is an optimisation: without one the app judges this profile
                log.exception('No native plan for %s under %s', self.name, key)
                prepared = None
            if prepared is not None:
                self.stages.append(prepared[1])
            self.plans[key] = prepared[0] if prepared is not None else None
        return self.plans[key]

    def _child(self):
        if self.process is None:
            self.process = subprocess.Popen([str(self.exe), 'deep-judge-score', FLAG], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                            stderr=subprocess.DEVNULL, text=True, creationflags=NO_WINDOW)
            out = self.process.stdout

            def read():
                for line in out:
                    self.replies.put(line)
                self.replies.put(None)
            threading.Thread(target=read, daemon=True, name='native-profile-judge').start()
        return self.process

    def score(self, fn, profile, source):
        """The miss score (>= 1) of `source` under `profile`, or None: the app's judge decides this one."""
        reply = self._ask(fn, profile, source, False)
        if reply is None:
            return None
        self.scored += 1
        return reply['score']

    def detailed(self, fn, profile, source):
        """`{'score', 'rows', 'problems'}` for a miss of `source` under `profile`, or None: the app's judge decides this one."""
        if self.broken or not detail_supported(self.exe):
            return None
        reply = self._ask(fn, profile, source, True, ahead=False)
        if reply is None or not isinstance(reply.get('rows'), list) or not isinstance(reply.get('problems'), list):
            return None
        self.scored += 1
        rows = [tuple(row) for row in reply['rows'] if isinstance(row, list) and len(row) == 3 and all(isinstance(c, str) for c in row)]
        return {'score': reply['score'], 'rows': rows, 'problems': [str(p) for p in reply['problems']]}

    def _ask(self, fn, profile, source, detail, ahead=True):
        """The child's reply for a miss (its score made >= 1), or None: an exact pair, a failure, a decline or no plan."""
        if self.broken or fn['name'] != self.name:
            return None
        from . import compiler_flags
        from .function_names import canonical_source
        if compiler_flags.known(self.net, profile['toolchain'], list(profile['flags'])):
            return None  # (a flag set this compiler refused before: the app's judge says so as it did)
        if ahead and (known := self.ahead.get((_key(profile), source))) is not None:
            return {'score': known}
        with self.lock:
            plan = self._plan(profile)
        if plan is None:
            return None
        text = canonical_source(fn, source)
        server = self._lanes()
        if server is not None:
            reply = server.judge_score(plan, text, detail=detail, timeout=REPLY_SECONDS)
            if reply is None:
                log.warning('The shared Rust lane process stopped answering judge_score; the app judges the rest of %s', self.name)
                self.broken = True
                return None
        else:
            with self.lock:
                try:
                    process = self._child()
                    request = {'plan': plan, 'source': text}
                    if detail:
                        request['detail'] = True
                    process.stdin.write(json.dumps(request) + '\n')
                    process.stdin.flush()
                    line = self.replies.get(timeout=REPLY_SECONDS)
                    if line is None:
                        raise OSError('the native judge ended')
                    reply = json.loads(line)
                except (OSError, ValueError, queue.Empty) as error:
                    log.warning('The native profile judge stopped (%s); the app judges the rest of %s', error, self.name)
                    self.broken = True
                    return None
        if reply.get('result') != 'scored' or reply.get('exact') or not isinstance(reply.get('score'), int):
            return None  # an exact pair, a compile failure, a declined source: the app's judge, as before
        reply['score'] = max(1, reply['score'])
        return reply

    def prefetch(self, fn, pairs):
        """Judge [(profile, source)] at once on the gateway's worker threads, keeping the misses for `score`. A pair that is exact,
        does not compile, is declined or has no plan is left out: the app's judge decides it when it is asked, exactly as before."""
        if self.broken or fn['name'] != self.name:
            return
        server = self._lanes()
        if server is None and not batch_supported(self.exe):
            return
        from . import compiler_flags
        from .function_names import canonical_source
        jobs = {}
        with self.lock:
            for profile, source in pairs:
                key = (_key(profile), source)
                if key in self.ahead or any(job[0] == key for job in jobs.values()):
                    continue
                if compiler_flags.known(self.net, profile['toolchain'], list(profile['flags'])):
                    continue
                if (plan := self._plan(profile)) is not None:
                    jobs[len(jobs)] = (key, plan, canonical_source(fn, source))
        if not jobs:
            return
        from . import deep_throughput
        workers = max(1, min(8, deep_throughput.width(False, 0)))
        if server is not None:
            payload = [{'id': number, 'plan': plan, 'source': text} for number, (_key_, plan, text) in jobs.items()]
            results = server.judge_batch(payload, workers=workers)
            if results is not None:
                for reply in results:
                    job = jobs.get(reply.get('id'))
                    if job is not None and reply.get('result') == 'scored' and not reply.get('exact') and isinstance(reply.get('score'), int):
                        self.ahead[job[0]] = max(1, reply['score'])
                return
            if not batch_supported(self.exe):
                return
        command = [str(self.exe), BATCH, '--workers', str(workers)]
        try:
            process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                                       encoding='utf-8', bufsize=1, creationflags=NO_WINDOW)
        except OSError as error:
            log.warning('The native profile judge could not start its batch (%s); %s is judged one by one', error, self.name)
            return

        def feed():
            with contextlib.suppress(OSError, ValueError):
                for number, (_key_, plan, text) in jobs.items():
                    process.stdin.write(json.dumps({'id': number, 'plan': plan, 'source': text}) + '\n')
                process.stdin.close()

        threading.Thread(target=feed, daemon=True, name='native-profile-prefetch').start()
        try:
            for line in process.stdout:
                try:
                    reply = json.loads(line)
                except ValueError:
                    continue
                job = jobs.get(reply.get('id'))
                if job is not None and reply.get('result') == 'scored' and not reply.get('exact') and isinstance(reply.get('score'), int):
                    self.ahead[job[0]] = max(1, reply['score'])
        finally:
            with contextlib.suppress(OSError):
                process.stdout.close()
            try:
                process.wait(timeout=20)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()

    def close(self):
        if self._lanes_server is not None:
            plans = [plan for plan in self.plans.values() if plan is not None]
            if plans:
                self._lanes_server.judge_evict(plans)
        if self.process is not None:
            with contextlib.suppress(OSError):
                self.process.stdin.close()
            try:
                self.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
        for stage in self.stages:
            shutil.rmtree(stage, ignore_errors=True)


def wanted(net, slug):
    """The gateway program when this function's pre-search profile checks can be scored natively, else None."""
    from . import rust_permuter
    if os.environ.get('DECOMP_RUST_PROFILE_JUDGE', '').strip().lower() in rust_permuter.DISABLED:
        return None
    if os.environ.get('DECOMP_RUST_JUDGE', '').strip().lower() in rust_permuter.DISABLED:
        return None
    exe = rust_permuter.program()
    return exe if exe is not None and supported(exe) else None


@contextlib.contextmanager
def session(net, slug, name, function_log=None):
    """Score this thread's profile checks for `name` natively until the block ends (nothing when the gateway cannot)."""
    exe = wanted(net, slug)
    if exe is None:
        yield None
        return
    scorer = Scorer(net, slug, name, exe)
    token = _CURRENT.set(scorer)
    try:
        yield scorer
    finally:
        _CURRENT.reset(token)
        scorer.close()
        if scorer.scored and function_log is not None:
            function_log(f'Pre-search profile checks: {scorer.scored} compile(s) scored by the native judge.')


def score(net, fn, profile, source):
    """A native miss score for the open session's function, or None (no session, or the app's judge must decide)."""
    scorer = _CURRENT.get()
    if scorer is None or scorer.net is not net:
        return None
    try:
        return scorer.score(fn, profile, source)
    except Exception:  # noqa: BLE001 - the native score is an optimisation: anything unexpected leaves the app's judge
        log.exception('Native profile score failed for %s', fn['name'])
        return None


def prefetch(net, fn, pairs):
    """Judge `pairs` ([(profile, source)], the sources as `score` will be given them) ahead, at once, for the open session's function. Nothing
    happens without a session, an older gateway or another function."""
    scorer = _CURRENT.get()
    if scorer is None or scorer.net is not net or not pairs:
        return
    try:
        scorer.prefetch(fn, pairs)
    except Exception:  # noqa: BLE001 - an optimisation: anything unexpected leaves the one-by-one path
        log.exception('Native profile prefetch failed for %s', fn['name'])


def detailed(net, fn, profile, source):
    """A native miss with its difference rows and link problems for the open session's function, or None (no session, an older
    gateway, or the app's judge must decide: an exact pair, a compile failure, a declined source)."""
    scorer = _CURRENT.get()
    if scorer is None or scorer.net is not net:
        return None
    try:
        return scorer.detailed(fn, profile, source)
    except Exception:  # noqa: BLE001 - an optimisation: anything unexpected leaves the app's judge
        log.exception('Native detailed score failed for %s', fn['name'])
        return None


def judge_with(net, proj, fn, toolchain, flags, source):
    """`net._judge_with`'s (exact, diff, problems), a miss taken from the native judge with its rows and link problems while a session
    is open: the prepass's screening compiles (the compiler preflight, the saved-baseline, relocated-source, saved-draft and
    draft-restart passes) linked and scored in Rust instead of in the lane's Python. An exact result, a compile failure, anything the
    native judge declines, or no session is judged by the app exactly as before: a match is always the app's."""
    from types import SimpleNamespace
    native = detailed(net, fn, {'toolchain': toolchain, 'flags': list(flags)}, source)
    if native is None:
        return net._judge_with(proj, fn, toolchain, list(flags), source)
    diff = SimpleNamespace(score=native['score'], rows=native['rows'], bytes_match=False)
    return False, diff, '\n'.join(native['problems'])
