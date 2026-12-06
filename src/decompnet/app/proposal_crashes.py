"""A repair that kills the proposal worker is skipped; the function's other repairs go on.

The proposal worker runs the repair families in a child process (deep_proposals.py). A family that crashes it (an abort in
native code, a stack overflow, the system killing it for memory) used to end the request after two fresh workers had
died the same way, and with it the whole Deep Permuter pass for the function: 205 of 229 failed passes on one game's
run were "Local proposal generator stopped (killed by signal N)", and the functions behind them never reached their
other repairs.

The child writes the repair stage it is running into a small file (`repair_generation._mark`); when it dies the parent
reads the name back. A stage blamed twice in one request (once may be the system's doing, not the repair's) is added to
the request's `_skip_stages`, which the child's next worker honours, and the request goes again; the stage stays skipped
for the same function in later requests (`KNOWN`). A request still crashing after `LIMIT` workers, or that dies outside
any stage, ends with an empty answer rather than an error: nothing was proposed, and the pass moves on.
"""
import json
import logging
import threading
from collections import Counter

LIMIT = 12  # workers one request may lose before it gives up with an empty answer
UNKNOWN_LIMIT = 3  # of those, the ones that died outside any repair stage (nothing to skip)
BLAMES = 2  # crashes in one stage before it is skipped for this function
MAX_FUNCTIONS = 4096
log = logging.getLogger('decompdecomp')
KNOWN = {}  # function name -> stages that crashed a worker on it
_LOCK = threading.Lock()


def _function(args):
    return args[1] if len(args) > 1 and isinstance(args[1], str) else ''


class Crashes:
    """One request's record of the workers it lost."""

    def __init__(self, request):
        self.original = request
        try:
            self.args, self.kwargs = json.loads(request)
        except (TypeError, ValueError):
            self.args, self.kwargs = [], {}
        self.function = _function(self.args)
        self.blame = Counter()
        self.lost = 0
        self.unknown = 0
        with _LOCK:
            self.skip = set(KNOWN.get(self.function, ())) if self.function else set()

    def request(self):
        """The request to send: as asked, plus the stages known to crash on this function."""
        if not self.skip:
            return self.original
        kwargs = {**self.kwargs, '_skip_stages': sorted(self.skip)}
        return json.dumps([self.args, kwargs], sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode()

    def crashed(self, error) -> bool:
        """Note a dead worker; True when the request should go again, False when it should end with `empty()`."""
        self.lost += 1
        stage = getattr(error, 'stage', '') or ''
        if not stage:
            self.unknown += 1
        else:
            self.blame[stage] += 1
            if self.blame[stage] >= BLAMES and stage not in self.skip:
                self.skip.add(stage)
                if self.function:
                    with _LOCK:
                        if len(KNOWN) >= MAX_FUNCTIONS and self.function not in KNOWN:
                            KNOWN.pop(next(iter(KNOWN)))
                        KNOWN.setdefault(self.function, set()).add(stage)
                log.warning('Repair stage %s crashed the proposal worker twice on %s (%s); it is skipped there and the '
                            'other repairs go on.', stage, self.function or 'a function', str(error).split('(')[-1].rstrip(').') or 'stopped')
        if self.unknown >= UNKNOWN_LIMIT or self.lost >= LIMIT:
            log.warning('Proposal workers kept stopping on %s (%d lost); its remaining repairs are left for another pass.',
                        self.function or 'a function', self.lost)
            return False
        return True

    def empty(self):
        """What a request that could not be answered gives: no proposals, and a note that the search is incomplete."""
        call = self.kwargs.get('_call')
        if call == 'batch':
            return {'value': [[] for _ in self.args], 'candidates': [], 'incomplete': True}
        if call:
            return {'value': [], 'candidates': [], 'incomplete': True}
        return {'candidates': [], 'incomplete': True, 'aliases': [],
                'generation': dict(calls=0, generated_stages=0, cache_hits=0, generation_ms=0.)}
