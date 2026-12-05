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


def _key(profile):
    return profile['toolchain'], tuple(profile['flags'])


class Scorer:
    """One function turn's native scorer: a child started on first use, a plan per profile, removed on close."""

    def __init__(self, net, slug, name, exe):
        self.net, self.slug, self.name, self.exe = net, slug, name, exe
        self.plans = {}  # profile key -> plan path, or None when the app's judge must judge it
        self.stages = []
        self.process = None
        self.replies = queue.Queue()
        self.lock = threading.Lock()
        self.broken = False
        self.scored = 0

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
        if self.broken or fn['name'] != self.name:
            return None
        from . import compiler_flags
        from .function_names import canonical_source
        if compiler_flags.known(self.net, profile['toolchain'], list(profile['flags'])):
            return None  # (a flag set this compiler refused before: the app's judge says so as it did)
        with self.lock:
            plan = self._plan(profile)
            if plan is None:
                return None
            try:
                process = self._child()
                process.stdin.write(json.dumps({'plan': plan, 'source': canonical_source(fn, source)}) + '\n')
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
        self.scored += 1
        return max(1, reply['score'])

    def close(self):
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
