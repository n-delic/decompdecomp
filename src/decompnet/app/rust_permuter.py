"""One deep search of one function, run by a Rust child process (`decomp-mcp-gateway deep-permute`).

The Python search (deep_permuter.Search) stays the reference and the fallback. When the installed gateway has the `deep-permute`
subcommand, `deep_permuter._full_run` asks `run` first: it starts one child for the function, relays what the child reports
into the same `log` the Python search writes to (so the sweep's rows, the progress bar and Stop show what they showed before),
and gives back a result shaped like `_run`'s. Many functions at once are many children: the sweep (or the lanes) already start
one search per function, and `SLOTS` bounds how many children this process keeps.

The child's side (fixed protocol, one JSON object per line):
  args    --project-db PATH --function ID --minutes F --max-variants N --profile N [--seed N]
  stdin   {"cmd":"stop"}
  stdout  {"type":"start"} {"type":"progress","tried","compiled","reused","best","elapsed","family"}
          {"type":"match","source","family"} {"type":"done","reason":"match|budget|stopped|exhausted|error","tried","best","message"}
It saves what it verifies in the project database itself, as the Python search does ("verified improvements are saved
immediately"); a match is also re-judged here through `net.attempt` when the database does not show it, so a child can never make
a function match that the app's judge would not.

A child that cannot be used (no binary, an older gateway, a project kind it does not search, a crash, a hang) raises
`Unavailable`; the caller logs why and runs the Python search with what is left of the budget. Setting `DECOMP_RUST_PERMUTER`
to `off` keeps the Python search; `on` skips the check that the gateway has the subcommand; anything else (the default) is automatic."""
import json
import logging
import os
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from collections import deque
from pathlib import Path

from .. import limits, permuter_claims
from ..hostenv import NO_WINDOW
from ..network import Network, NetworkError
from . import deep_memory, error_reports, lane_status, process_names

log = logging.getLogger("decompdecomp")

SUBCOMMAND = 'deep-permute'
LANES_SUBCOMMAND = 'deep-lanes'
STOP_SECONDS = 5.0     # a child asked to stop has this long to say `done` before it is terminated
GRACE_SECONDS = 120.0  # a child may run this far past its own budget (compiles in flight, final saves) before it counts as hung
POLL_SECONDS = 0.25
PROBE_SECONDS = 3.0
QUIET_SECONDS = 20.0  # a child silent this long is shown as waiting, so its card does not look frozen
PROGRESS_LINE_SECONDS = 30.0  # one line in the activity log this often; the progress bar updates on every report
DISABLED = ('0', 'off', 'false', 'no')
FORCED = ('on', 'force', 'always')
# What `done.reason` says, in the words the Python search and the sweep's rows already use.
REASONS = {'match': 'Matched', 'budget': 'Time or candidate limit reached', 'stopped': 'Stopped by the search',
           'exhausted': 'Current candidate families finished'}


class Unavailable(Exception):
    """The Rust search could not take or finish this function. `tested` and `seconds` are what it had already spent, which the
    caller takes off the Python search's budget."""

    def __init__(self, message, *, tested=0, seconds=0.0, quiet=False):
        super().__init__(message)
        self.tested, self.seconds, self.quiet = tested, seconds, quiet  # quiet: Python was always going to search this one


def mode():
    value = os.environ.get('DECOMP_RUST_PERMUTER', '').strip().lower()
    return 'off' if value in DISABLED else 'on' if value in FORCED else 'auto'


_PROBED = {}
PROBE_RETRY_SECONDS = 30.0  # a probe that could not run (timeout, a gateway still being replaced) is asked again after this long
_PROBE_FAILED = {}  # key -> when its probe last failed to run (not: answered "no")


def _probe_failed(key):
    """Remember that the probe for `key` could not run, so the answer stored for it is a guess that expires."""
    _PROBE_FAILED[key] = time.monotonic()


def _probe_expired(key):
    """Forget `key`'s answers when its probe failed to run and the retry delay has passed: a gateway that took longer than
    PROBE_SECONDS to answer once (a busy machine at start) must not look unsupported until the app restarts, which made a
    Rust-searched pass start a Python child per lane instead of one coordinator."""
    failed = _PROBE_FAILED.get(key)
    if failed is None or time.monotonic() - failed < PROBE_RETRY_SECONDS:
        return
    _PROBE_FAILED.pop(key, None)
    for name in [name for name in _PROBED if name == key or name.startswith(key + '#')]:
        del _PROBED[name]


def _supports(exe):
    """Whether this gateway build has `deep-permute`: asked once per program, without starting a search (again after
    PROBE_RETRY_SECONDS when the probe could not run)."""
    key = str(exe)
    _probe_expired(key)
    if key not in _PROBED:
        try:
            reply = subprocess.run([key, SUBCOMMAND, '--help'], capture_output=True, text=True, timeout=PROBE_SECONDS, check=False,
                                   creationflags=NO_WINDOW)
            text = reply.stdout + reply.stderr
            _PROBED[key] = reply.returncode == 0 and '--project-db' in text
            _PROBED[key + '#native'] = _PROBED[key] and '--judge-plan' in text
            _PROBED[key + '#all_repairs'] = _PROBED[key] and '--search-profile' in text
            _PROBED[key + '#records'] = _PROBED[key + '#native'] and '--records-scope' in text
            _PROBED[key + '#seeds'] = _PROBED[key] and '--seed-candidates' in text
            _PROBED[key + '#trials'] = _PROBED[key + '#native'] and '--trial-scope' in text
            _PROBED[key + '#expand'] = _PROBED[key + '#seeds'] and 'expand?' in text
            _PROBED[key + '#climb'] = _PROBED[key + '#expand'] and 'climb?' in text
            _PROBED[key + '#arm'] = _PROBED[key + '#native'] and 'judge plans: mips, arm' in text
            _PROBED[key + '#rank'] = _PROBED[key] and '--rank-immediates' in text
            _PROBED[key + '#objdiff'] = _PROBED[key + '#native'] and '--draft-source' in text and 'objdiff' in text
            _PROBED[key + '#extend'] = _PROBED[key] and '--extend-minutes' in text
            _PROBED[key + '#native_improvements'] = _PROBED[key + '#records'] and '--improvement-agent' in text
        except (OSError, subprocess.SubprocessError):
            _PROBED[key] = _PROBED[key + '#native'] = _PROBED[key + '#all_repairs'] = _PROBED[key + '#records'] = False
            _PROBED[key + '#seeds'] = _PROBED[key + '#arm'] = _PROBED[key + '#expand'] = _PROBED[key + '#rank'] = False
            _PROBED[key + '#trials'] = _PROBED[key + '#climb'] = _PROBED[key + '#objdiff'] = _PROBED[key + '#extend'] = False
            _PROBED[key + '#native_improvements'] = False
            _probe_failed(key)
    return _PROBED[key]


def learnt_first(net, slug, *, rank_candidates=False, all_repairs=False):
    """Whether this function's search takes the learnt rewrites (mined_rules) as its first phase (`--seed-candidates`), so the Python
    prepass leaves them out (deep_permuter.mined_rule_pass). The Rust phase judges them as that pass did: in its order, one at a time,
    each under its own family, ending at the first that beats the saved best, which the engine then starts from; an improvement or a
    match goes through the app's judge as every other. Not for an all-repairs pass (the Python pass keeps its own order there), and
    `DECOMP_RUST_LEARNT=off` keeps them in the Python prepass."""
    if all_repairs or os.environ.get('DECOMP_RUST_LEARNT', '').strip().lower() in DISABLED or _eligible(net, slug, rank_candidates, all_repairs) or net.fork_slug(slug):
        return False
    exe = program()
    return exe is not None and _supports(exe) and bool(_PROBED.get(str(exe) + '#seeds'))


def relocated_first(net, slug, *, rank_candidates=False, all_repairs=False):
    """Whether this function's search runs the relocated-call-base repair (`Search.repair_relocated_source`, its
    direct_relocated_call_base branch) as its first phase: the child judges the saved C natively and makes the repairs from its rows
    with the repair library's Rust module (`expand` of `--seed-candidates`), so the Python prepass leaves that branch out. Only with the
    native judge (the app's judge gives the child no rows) and the engine library (where the module is); `DECOMP_RUST_RELOCATED=off`
    keeps it in Python. The unsigned-float-bias branch stays in Python: it reads the game's data for a symbol the repair picks."""
    if (all_repairs or os.environ.get('DECOMP_RUST_RELOCATED', '').strip().lower() in DISABLED
            or os.environ.get('DECOMP_RUST_JUDGE', '').strip().lower() in DISABLED or _eligible(net, slug, rank_candidates, all_repairs) or net.fork_slug(slug)):
        return False
    exe = program()
    if exe is None or not _supports(exe) or not _PROBED.get(str(exe) + '#expand') or not _PROBED.get(str(exe) + '#native'):
        return False
    from . import native_library
    return native_library.engine_library() is not None


def diff_gated_first(net, slug, *, rank_candidates=False, all_repairs=False):
    """Whether this function's search may run the saved-draft and draft-restart passes (`Search.repair_saved_drafts`,
    `Search.draft_restart_pass`) as its first phase: the child judges each saved draft and the machine draft natively and makes their
    repairs from its rows with the repair library's Rust router (`diff_gated_repairs.proposals`, the port of app/diff_gated_repairs.py),
    the draft's as a climb (`expand.climb`). Only with the native judge, a gateway that climbs and an engine library that has the
    router; whether a function's compiler is one the router covers yet is `diff_gated_covers`. `DECOMP_RUST_DIFF_GATED=off` keeps both
    passes in Python."""
    if (all_repairs or os.environ.get('DECOMP_RUST_DIFF_GATED', '').strip().lower() in DISABLED
            or os.environ.get('DECOMP_RUST_JUDGE', '').strip().lower() in DISABLED or _eligible(net, slug, rank_candidates, all_repairs) or net.fork_slug(slug)):
        return False
    exe = program()
    if exe is None or not _supports(exe) or not _PROBED.get(str(exe) + '#climb') or not _PROBED.get(str(exe) + '#native'):
        return False
    return library_call('diff_gated_repairs.covers', 'mips', 'ido-7.1') is not None


_LIBRARIES = {}


def library_call(name, *args):
    """`name(*args)` in the engine library the gateway loads (native_library.engine_library), decoded from JSON; None when there is
    no library or it has no answer (`ni`, or a library from before the function)."""
    import ctypes

    from decomprepair._rust_core import _enc

    from . import native_library
    path = native_library.engine_library()
    if path is None:
        return None
    key = str(path)
    if key not in _LIBRARIES:
        try:
            library = ctypes.CDLL(key)
            call, free = library.decomprepair_dispatch_json, library.decomprepair_free
        except (OSError, AttributeError):
            call = free = None
        else:
            call.restype = ctypes.c_void_p
            call.argtypes = [ctypes.c_char_p, ctypes.c_size_t, ctypes.c_char_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
            free.argtypes = [ctypes.c_void_p, ctypes.c_size_t]
        _LIBRARIES[key] = (call, free)
    call, free = _LIBRARIES[key]
    if call is None:
        return None
    payload, function = '\t'.join(_enc(arg) for arg in args).encode(), name.encode()
    length = ctypes.c_size_t(0)
    pointer = call(function, len(function), payload, len(payload), ctypes.byref(length))
    if not pointer:
        return None
    try:
        return json.loads(ctypes.string_at(pointer, length.value))
    finally:
        free(pointer, length.value)


def diff_gated_covers(arch, toolchain):
    """Whether the library's Rust router answers for every function this compiler builds (its other paths are still the app's)."""
    return library_call('diff_gated_repairs.covers', arch, toolchain) is True


def _diff_gated_seeds(net, slug, fn):
    """The saved drafts and the machine draft as expanding seeds (deep_permuter.diff_gated_seeds), or [] when neither pass would run
    or the router does not cover this function's compiler (the Python passes then run in the prepass)."""
    from .deep_permuter import diff_gated_seeds
    return diff_gated_seeds(net, net.project_row(slug, sync=False), fn)


def _relocated_seed(net, slug, fn):
    """The saved C as an expanding seed (`direct_relocated_call_base.variants` on its rows), or None when the pass would not run."""
    from .deep_permuter import relocated_call_base_eligible
    proj = net.project_row(slug, sync=False)
    if not relocated_call_base_eligible(net, proj, fn):
        return None
    header = net._context(proj['id'], fn['unit'])['header']
    return {'family': 'relocated_source_baseline', 'source': fn['best_source'],
            'expand': {'call': 'direct_relocated_call_base.variants', 'args': ['$source', fn['name'], header, '$rows']}}


def _learnt_seeds(net, slug, fn, folder):
    """The learnt rewrites of the function's saved C, written for `--seed-candidates`, or None when there are none: the candidates
    `Search.mined_rule_pass` would have tried, made by the same code from the same C."""
    from . import mined_rules
    from .deep_permuter import _candidate_source
    from .progress import ProgressMoved
    if not fn['best_score']:
        return None
    try:
        source = _candidate_source(fn, fn['best_score'])
    except ProgressMoved:
        return None
    seeds = [{'family': family, 'source': text} for family, text in mined_rules.variants(net, net.project_row(slug)['arch'], source, fn['name'])]
    if not seeds:
        return None
    path = Path(folder) / 'learnt-rewrites.json'
    path.write_text(json.dumps(seeds))
    return path, len(seeds)


def _all_repairs_supported(exe):
    """Whether this gateway build takes `--search-profile all_repairs` (older builds do not: their all-repairs passes stay in Python)."""
    return _supports(exe) and bool(_PROBED.get(str(exe) + '#all_repairs'))


def _native_judge(exe, net, slug, name):
    """(plan file, its stage folder) when the child can compile, link and score on its own threads for this function, else None
    (the app's judge, one Python child per worker, judges every candidate). `DECOMP_RUST_JUDGE=off` keeps that."""
    if os.environ.get('DECOMP_RUST_JUDGE', '').strip().lower() in DISABLED or not _supports(exe) or not _PROBED.get(str(exe) + '#native'):
        return None
    from . import deep_judge_plan
    try:
        if not net.fork_slug(slug):
            from . import profile_detection
            proj = net.project_row(slug)
            if profile_detection.suggested(net, proj, net._function(name, slug)):
                # (the native judge compiles under the function's own settings only: the app's judge also scores each
                # candidate under the profiles compiler detection found, deep_judge_worker)
                _native_judge.why = 'compiler detection found other profiles for this function; the app judges each under them'
                return None
        if net.fork_slug(slug):
            plan, _native_judge.why = deep_judge_plan.prepare_explained(net, slug, name)
            return plan
        proj = net.project_row(slug)
        if deep_judge_plan.processor_of(net.console(proj), proj) == 'arm' and not _PROBED.get(str(exe) + '#arm'):
            return None  # an older gateway cannot read an ARM plan: the app's judge
        return deep_judge_plan.prepare(net, slug, name)
    except Exception:  # noqa: BLE001 - the native judge is an optimisation: whatever stops its plan leaves the app's judge
        log.exception('The native judge could not be planned for %s; the app judges its candidates.', name)
        return None


def _records_scope(exe, net, slug, fn):
    """The scope the child files a trial's records under (`experiment_evidence.build_scope`: the target and the compiler's identity),
    when this gateway writes them itself (gateway/src/deep_records.rs), else ''. Python computes it once because it is the one that
    knows the project's compiler settings; the child writes what `deep_records.write` would, in the project's own database, so the
    app's judge process is not needed for them. `DECOMP_DEEP_NATIVE_RECORDS=off` keeps the app writing them."""
    if (os.environ.get('DECOMP_DEEP_NATIVE_RECORDS', '').strip().lower() in DISABLED
            or os.environ.get('DECOMP_DEEP_JUDGE_RECORDS', '').strip().lower() in DISABLED or not _PROBED.get(str(exe) + '#records')):
        return ''
    from . import experiment_evidence
    try:
        return experiment_evidence.build_scope(net, net.project_row(slug), fn)
    except Exception:  # noqa: BLE001 - records are advisory: without a scope the app's judge writes them
        log.exception('The records scope could not be computed for %s; the app writes the records.', fn['name'])
        return ''


_native_judge.why = ''


def _trial_scope(exe, net, fn):
    """The scope the child reads and writes judged misses under in `reuse_trials` (gateway/src/deep_trials.rs): the Python
    search's own (`agent_tokens.target_scope` of the saved C, which covers the target, the compiler and its flags, the header
    and the build inputs), so a candidate the first look or a Python search judged is not compiled again, nor the other way
    round. '' when the gateway cannot, or the scope cannot be computed: the child then remembers only what it saw itself."""
    if not _PROBED.get(str(exe) + '#trials'):
        return ''
    from . import agent_tokens
    try:
        return agent_tokens.target_scope(net, fn, '')
    except Exception:  # noqa: BLE001 - the cache is advisory: without a scope every candidate is compiled
        log.exception('The trial scope could not be computed for %s; the Rust search compiles every candidate.', fn['name'])
        return ''


def program():
    """The gateway program that can search, or None (the Python search runs)."""
    chosen = mode()
    if chosen == 'off':
        return None
    from . import mcp_gateway
    exe = mcp_gateway.program()
    if exe is None:
        return None
    return exe if chosen == 'on' or _supports(exe) else None


_SLOTS = {}
_SLOTS_LOCK = threading.Lock()


def slots(maximum=False):
    """The semaphore that bounds this process's children: one per core and a half in a maximum-throughput pass, else what compiles
    may use. `DECOMP_RUST_PERMUTER_CHILDREN` sets it."""
    with _SLOTS_LOCK:
        if 'semaphore' not in _SLOTS:
            from . import deep_throughput
            try:
                count = int(os.environ.get('DECOMP_RUST_PERMUTER_CHILDREN') or 0)
            except ValueError:
                count = 0
            count = count if count > 0 else max(1, deep_throughput.lanes(maximum))
            _SLOTS['semaphore'], _SLOTS['count'] = threading.BoundedSemaphore(count), count
        return _SLOTS['semaphore']


def workers(maximum=False, running=1):
    """Compiles one child runs at once: what the app lets compile (`deep_throughput.width`) shared between the children running when it
    starts, as the Python search's lanes share it. A child's own default (4) times every child the app runs oversubscribed the
    machine: eight children on an eight-core Mac were thirty-two compilers. A lone search gets the whole width, and the children that
    start after it split what is left of the share (the first keeps what it was given: the total stays near the width, not on it).
    `DECOMP_RUST_PERMUTER_WORKERS` sets it."""
    from . import deep_throughput
    try:
        chosen = int(os.environ.get('DECOMP_RUST_PERMUTER_WORKERS') or 0)
    except ValueError:
        chosen = 0
    if chosen > 0:
        return chosen
    return max(1, deep_throughput.width(maximum, 0) // max(1, running))


def _enter():
    """One more child running: how many are, this one included."""
    with _SLOTS_LOCK:
        _SLOTS['running'] = _SLOTS.get('running', 0) + 1
        return _SLOTS['running']


def _leave():
    with _SLOTS_LOCK:
        _SLOTS['running'] = max(0, _SLOTS.get('running', 1) - 1)


def _reset_slots():
    with _SLOTS_LOCK:
        _SLOTS.clear()


def engine_context(net, slug, fn):
    """What the search engine's repairs read about the function, as `Config` keys of decomp-repair's `search` (the same context the
    Python search gives `library_registry.draft_context`): `arch`, `header`, `asm`, the compiler `flags`, the float `words`
    ({symbol: word}), the callees' matched C (`callees`) and the target's jump `tables` ([[low, [targets]]]). Every piece is read on its
    own and a failing one is left out with a warning, so the engine runs on less rather than not at all. The engine reads this once, for
    the source the search starts from; Python re-reads the callees' evidence for each new best source, which this does not."""
    context = {}
    if net.fork_slug(slug):  # (the ROM-mode pieces below read the ROM's headers, floats and jump tables)
        try:
            proj = net.project_row(slug)
            context['arch'] = proj['arch']
            header = net.forks.permuter_header(slug, fn['name'])
            if header:
                context['header'] = header
        except Exception as error:  # noqa: BLE001 - optional context: the engine runs without it
            log.warning('The Rust search engine gets less context for %s: %s', fn['name'], error)
        return context

    def piece(name, read):
        try:
            value = read()
            if value not in (None, '', [], {}):
                context[name] = value
        except Exception as error:  # noqa: BLE001 - optional context: the engine runs without it, and this says why it is thinner
            log.warning('The Rust search engine gets less context (%s) for %s: %s', name, fn['name'], error)

    try:
        # As stored: syncing saved progress first verified other functions' saved C under this search's claim, and a context read
        # failed on that ("you hold another claim", a row read with .get), leaving the engine without arch, header or asm.
        proj = net.project_row(slug, sync=False)
    except Exception as error:  # noqa: BLE001
        log.warning('The Rust search engine gets less context for %s: %s', fn['name'], error)
        return context
    source = dict(fn).get('best_source') or ''
    piece('arch', lambda: proj['arch'])
    piece('header', lambda: net._context(proj['id'], fn['unit'])['header'] or '')  # a row, as Search reads it: it has no .get

    def asm():
        from . import repair_asm
        return repair_asm.current(net, proj, dict(fn).get('asm') or '', source)

    piece('asm', asm)

    def flags():
        from ..project import compiler_for
        return [] if net.fork_slug(slug) else list(compiler_for(net.cfg(proj), fn['vram'], fn).get('flags') or [])

    piece('flags', flags)

    def words():
        from . import float_literal_words
        return {} if net.fork_slug(slug) else float_literal_words.read(net, proj, fn)

    piece('words', words)

    def callees():
        from . import draft_repairs
        return draft_repairs.capture_followup_repairs.callee_evidence(net, proj, fn, source)

    piece('callees', callees)

    def tables():
        from . import switch_tables
        return [[low, list(targets)] for low, targets in switch_tables.read(net, proj, fn)]

    piece('tables', tables)

    def layouts():
        # The function's earlier attempts whose layout the search may borrow for a structural change that helped
        # (`layout_frontiers.saved`: at most 32 private attempts, never a verdict): the engine's `layouts` key.
        from . import layout_frontiers
        context = net._context(proj['id'], fn['unit'])  # a row (no .get), or None for a unit with no context
        header = (context['header'] if context else '') or ''
        return [] if net.fork_slug(slug) else list(layout_frontiers.saved(net, proj, fn, source, header))

    piece('layouts', layouts)
    return context


def _engine_arguments(net, slug, fn):
    """`--engine-lib` and `--engine-config` for the child: decomp-repair's Rust search engine (the library the app built from its
    pin, app/native_library.py) and `engine_context`. Without that library the child keeps its stand-in engine, which says so in its
    `start` event."""
    from . import native_library
    library = native_library.engine_library()
    if library is None:
        return []
    context = engine_context(net, slug, fn)
    if feedback_enabled():
        context['feedback'] = True
    return ['--engine-lib', str(library), '--engine-config', json.dumps(context)]


def feedback_enabled():
    """Whether the engine learns from what each candidate compiled to (decomp-repair's `feedback`, the Python search's
    `Feedback.order`: a repair family whose children leave their parent's compiled output unchanged has its siblings tried later).
    `DECOMP_RUST_FEEDBACK=on` turns it on; it stays off until it has been measured on real projects."""
    return os.environ.get('DECOMP_RUST_FEEDBACK', '').strip().lower() in ('1', 'on', 'true', 'yes')


def _stand_in_allowed():
    """Whether a search without the library's engine may run the child's stand-in engine: only on explicit opt-in (tests, a
    developer trying the child), never in a real pass."""
    return os.environ.get('DECOMP_RUST_STAND_IN', '').strip().lower() in ('1', 'on', 'true', 'yes')


_LIBRARY_NOTED = []


def _note_missing_library():
    """Say once per process why Rust searches go to Python: the library is being built, or missing (and why)."""
    if _LIBRARY_NOTED:
        return
    _LIBRARY_NOTED.append(True)
    from . import native_library
    log.warning('Deep searches run in Python until the repair library is ready: %s.', missing_library_reason(native_library))


def missing_library_reason(native_library):
    if getattr(native_library.repair_library, 'state', '') == 'building':
        return 'it is being built in the background'
    pin = native_library.repair_library_pin()
    package = native_library.package_folder()
    if pin is None:
        return 'its pin (repair_library.toml) is missing or incomplete'
    if package is None:
        return 'there is no package folder to build it in'
    library = package / 'bin' / native_library._rust_lib_name()
    if not library.is_file():
        return f'it is not built ({library} is missing)'
    try:
        built = (package / 'bin' / native_library.REPAIR_LIBRARY_MARK).read_text(encoding='ascii').strip()
    except OSError:
        built = 'unknown'
    return f"the built library is for another decomp-repair ref (built {built}, pinned {pin['ref']})"


def wants(net, slug, *, rank_candidates=False, all_repairs=False):
    """Whether a Rust child would take this function now (a gateway that can search, and nothing in the function's mode it cannot do)."""
    return not _eligible(net, slug, rank_candidates, all_repairs) and program() is not None


def why_python(net, slug, *, rank_candidates=False, all_repairs=False):
    """Why this function's search runs in Python, as a sentence for the search log, or '' when a Rust child takes it. The log says which
    engine searched every time, so a user is never left guessing whether a run used Rust."""
    if mode() == 'off':
        return 'DECOMP_RUST_PERMUTER=off'
    reason = _eligible(net, slug, rank_candidates, all_repairs)
    if reason:
        return reason
    if program() is None:
        return 'this gateway build has no Rust search (deep-permute)'
    return ''


_WARNED = set()


def _describe_start(event, judge):
    """(line for the search log, warning or '') from the child's `start` event: which engine and which judge this run uses."""
    stand_in = event.get('engine') != 'rust-search'
    engine = 'its stand-in engine (adjacent-statement swaps only)' if stand_in else "decomp-repair's search engine"
    workers = int(event.get('workers') or 0)
    line = (f"Search engine: Rust ({engine}; {'native judge' if judge == 'native' else 'the app judge'}"
            f"{f', {workers} workers' if workers else ''}).")
    warning = ''
    if stand_in:
        why = event.get('engine_fallback') or 'the engine library was not found'
        warning = ('Warning: the Rust search is running on its stand-in engine, which tries far fewer rewrites than the full search '
                   f'({why}). The library is built in the background from the pinned decomp-repair release (app/native_library.py); '
                   'until it is installed, set DECOMP_RUST_PERMUTER=off to keep the Python search.')
    return line, warning


def rooms_enabled():
    """Whether the Rust search may take a function of a project linked to a friend's room: on unless `DECOMP_RUST_ROOMS=off`. The child
    has no link to the host: misses are judged natively in Rust (unless `DECOMP_RUST_ROOM_JUDGE=off`), while every improvement
    (`0 < score < best`, since `--improvement-agent` is omitted) and exact match (`score == 0`) goes to the app's judge (`HostJudge` /
    `deep_judge_worker --room`), which holds the link and sends matches and improvements through the same `deep_room` path the Python
    search uses."""
    return os.environ.get('DECOMP_RUST_ROOMS', '').strip().lower() not in DISABLED


def _eligible(net, slug, rank_candidates, all_repairs):
    """Why this search stays in Python, or ''. The child searches a ROM project's own database; the rest of what the Python search
    does for a room, an imported build or a ranked order is not in its protocol yet. An all-repairs pass is the library's own
    `all_repairs` profile (`--search-profile`), so it needs a gateway that takes that flag and the library's engine to run it."""
    if slug in getattr(net, 'links', ()) and not rooms_enabled():
        return 'a room search needs the host (DECOMP_RUST_ROOMS=off keeps rooms on the Python search)'
    if net.fork_slug(slug):
        # A project-mode function (a fork of a public decomp, a GameCube, Wii, DS or PC project) is searched by the Rust child only with
        # its native objdiff judge (deep_objdiff_plan.py), and only when DECOMP_RUST_OBJDIFF=on: it is judged by objdiff, not linked.
        from . import deep_objdiff_plan
        if not deep_objdiff_plan.enabled():
            return 'imported builds are searched in Python (DECOMP_RUST_OBJDIFF=on lets the Rust search take them)'
        if rank_candidates:
            return 'ranked passes are searched in Python in a project-mode game'
        exe = program()
        if exe is not None and _supports(exe) and not _PROBED.get(str(exe) + '#objdiff'):
            return 'this gateway cannot judge project-mode functions (objdiff)'
    if rank_candidates and not _rank_supported():
        return 'ranked passes need a gateway that ranks candidates (--rank-immediates), so they are searched in Python'
    return ''


def _rank_supported():
    """Whether this build's Rust search ranks its batches by the target's constants (`--rank-immediates`, gateway/src/deep_rank.rs),
    as app/deep_candidate_order.py does in the Python search. An older gateway does not: a ranked pass then stays in Python."""
    exe = program()
    return exe is not None and _supports(exe) and _PROBED.get(str(exe) + '#rank', False)


def _rank_arguments(net, slug, fn):
    """`--rank-immediates` for a ranked pass: the target's LUI/ORI constants the Python order ranks against, read by the app (the
    processor's `split_immediates`, relocations left out). None to rank: no argument, as the Python order then leaves batches alone."""
    from .deep_candidate_order import target_immediates
    target = target_immediates(net.project_row(slug, sync=False), fn)
    return ['--rank-immediates', ','.join(f'{value:#x}' for value in sorted(target))] if target else []


def _readers(process, events, errors):
    def out():
        for line in process.stdout:
            line = line.strip()
            if not line:
                continue
            try:
                events.put(json.loads(line))
            except ValueError:
                errors.append(line[:300])  # a line that is not the protocol is a diagnostic, kept for the error message
        events.put(None)

    def err():
        for line in process.stderr:
            errors.append(line.strip()[:300])
        error_reports.rust_stopped('deep-permute', errors, process.wait())

    for target, name in ((out, 'rust-permuter-out'), (err, 'rust-permuter-err')):
        threading.Thread(target=target, daemon=True, name=name).start()


def _send(process, command):
    try:
        process.stdin.write(json.dumps({'cmd': command}) + '\n')
        process.stdin.flush()
    except (OSError, ValueError):
        pass  # (it already exited)


def _end(process):
    """Stop a child that is still running: ask, wait, then terminate, then kill."""
    if process.poll() is None:
        _send(process, 'stop')
        try:
            process.wait(STOP_SECONDS)
        except subprocess.TimeoutExpired:
            process.terminate()
            try:
                process.wait(STOP_SECONDS)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
    for pipe in (process.stdin, process.stdout, process.stderr):
        try:
            pipe.close()
        except (OSError, ValueError):
            pass


class _Child:
    """A search in a `deep-permute` process of its own: what an older gateway (no `deep-lanes`) or `DECOMP_RUST_LANES=off` runs."""

    def __init__(self, command, environment):
        try:
            self.process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                            encoding='utf-8', bufsize=1, env=environment, creationflags=NO_WINDOW)
        except OSError as error:
            raise Unavailable(f'the Rust search could not start ({error})') from error
        deep_memory.watch(self.process)
        self.events, self.errors = queue.Queue(), deque(maxlen=12)
        _readers(self.process, self.events, self.errors)

    def stop(self):
        _send(self.process, 'stop')

    def wait(self):
        return self.process.wait()

    def end(self):
        _end(self.process)


def lanes_enabled():
    """`DECOMP_RUST_LANES=off` gives every Rust search its own `deep-permute` process again (and frontier picks their own
    `deep-frontier` process), as before the shared lane process."""
    return os.environ.get('DECOMP_RUST_LANES', '').strip().lower() not in DISABLED


def _lanes_supported(exe):
    """Whether this gateway has `deep-lanes` (asked once per program with `--help`, like `deep-permute`)."""
    key = str(exe) + '#lanes'
    _probe_expired(key)
    if key not in _PROBED:
        try:
            reply = subprocess.run([str(exe), LANES_SUBCOMMAND, '--help'], capture_output=True, text=True, timeout=PROBE_SECONDS,
                                   check=False, creationflags=NO_WINDOW)
            _PROBED[key] = reply.returncode == 0 and '"turn"' in reply.stdout and '"frontier"' in reply.stdout
        except (OSError, subprocess.SubprocessError):
            _PROBED[key] = False
            _probe_failed(key)
    return _PROBED[key]


def _adaptive_supported(exe):
    """Whether this gateway's `deep-lanes` answers adaptive repair weights (gateway/src/adaptive.rs): an older one does not."""
    key = str(exe) + '#adaptive'
    _probe_expired(key)
    if key not in _PROBED:
        try:
            reply = subprocess.run([str(exe), LANES_SUBCOMMAND, '--help'], capture_output=True, text=True, timeout=PROBE_SECONDS,
                                   check=False, creationflags=NO_WINDOW)
            _PROBED[key] = reply.returncode == 0 and '"weights"' in reply.stdout and '"adaptive_record"' in reply.stdout
        except (OSError, subprocess.SubprocessError):
            _PROBED[key] = False
            _probe_failed(key)
    return _PROBED[key]


def adaptive_enabled():
    """`DECOMP_RUST_ADAPTIVE=off` keeps the adaptive repair weights in Python (app/adaptive_repairs.py)."""
    return os.environ.get('DECOMP_RUST_ADAPTIVE', '').strip().lower() not in DISABLED


def adaptive_server():
    """The running lane process when it holds the adaptive repair weights, else None. Never starts one: the weights are asked for
    outside deep passes too (the permuter, iterative repairs), and only a pass that already runs the lane process should use it."""
    if not adaptive_enabled():
        return None
    with _SERVER_LOCK:
        server, exe = _SERVER.get('server'), _SERVER.get('exe')
    if server is None or not server.alive() or not _adaptive_supported(exe):
        return None
    return server


def _generate_supported(exe):
    """Whether this gateway's `deep-lanes` answers proposal calls (gateway/src/deep_generate.rs): an older one ignores them."""
    key = str(exe) + '#generate'
    _probe_expired(key)
    if key not in _PROBED:
        try:
            reply = subprocess.run([str(exe), LANES_SUBCOMMAND, '--help'], capture_output=True, text=True, timeout=PROBE_SECONDS,
                                   check=False, creationflags=NO_WINDOW)
            _PROBED[key] = reply.returncode == 0 and '"generate"' in reply.stdout
        except (OSError, subprocess.SubprocessError):
            _PROBED[key] = False
            _probe_failed(key)
    return _PROBED[key]


def host_judge_enabled():
    """`DECOMP_RUST_HOST_JUDGE=off` keeps per-function `deep_judge_worker` child processes inside `deep-lanes`."""
    return os.environ.get('DECOMP_RUST_HOST_JUDGE', '').strip().lower() not in DISABLED


def native_improvements_enabled():
    """`DECOMP_RUST_NATIVE_IMPROVEMENTS=off` routes non-matching improvements (`0 < score < best`) back through Python's judge."""
    return os.environ.get('DECOMP_RUST_NATIVE_IMPROVEMENTS', '').strip().lower() not in DISABLED


def _host_judge_supported(exe):
    """Whether this gateway's `deep-lanes` routes judge/records/parity requests back over stdio (`judge_reply`), avoiding
    per-function `deep_judge_worker` Python processes."""
    key = str(exe) + '#host_judge'
    _probe_expired(key)
    if key not in _PROBED:
        try:
            reply = subprocess.run([str(exe), LANES_SUBCOMMAND, '--help'], capture_output=True, text=True, timeout=PROBE_SECONDS,
                                   check=False, creationflags=NO_WINDOW)
            _PROBED[key] = reply.returncode == 0 and '"judge_reply"' in reply.stdout
        except (OSError, subprocess.SubprocessError):
            _PROBED[key] = False
            _probe_failed(key)
    return _PROBED[key]


def generate_server():
    """The lane process (started on demand) when its gateway answers proposal calls, else None (app/rust_generate.py)."""
    server = lane_server()
    if server is None:
        return None
    with _SERVER_LOCK:
        exe = _SERVER.get('exe')
    return server if exe and _generate_supported(exe) else None


def _judge_score_supported(exe):
    """Whether this gateway's `deep-lanes` answers `judge_score` and `judge_batch` requests in-process."""
    key = str(exe) + '#judge_score'
    _probe_expired(key)
    if key not in _PROBED:
        try:
            reply = subprocess.run([str(exe), LANES_SUBCOMMAND, '--help'], capture_output=True, text=True, timeout=PROBE_SECONDS,
                                   check=False, creationflags=NO_WINDOW)
            _PROBED[key] = reply.returncode == 0 and '"judge_score"' in reply.stdout and '"judge_batch"' in reply.stdout
        except (OSError, subprocess.SubprocessError):
            _PROBED[key] = False
            _probe_failed(key)
    return _PROBED[key]


def judge_server(exe=None):
    """The shared `deep-lanes` process when it answers `judge_score`/`judge_batch` in-process, else None."""
    server = lane_server(exe)
    if server is None:
        return None
    with _SERVER_LOCK:
        used = _SERVER.get('exe') or (str(exe) if exe is not None else None)
    return server if used and _judge_score_supported(used) else None


class LaneServer:
    """One long-lived `decomp-mcp-gateway deep-lanes` per app or lane process (gateway/src/deep_lanes.rs). Each Rust search is a
    turn on its own thread there and each frontier pick of the Python search a request answered in-process, instead of a new
    process for every function and every pick: starting `deep-frontier` from a large Python process cost a deep pass's lanes
    about 520 CPU seconds. A turn is exactly a `deep-permute` run with the same arguments; only the process is shared."""

    def __init__(self, exe, environment=None):
        environment = environment or {key: value for key, value in os.environ.items() if key != 'DECOMP_GATEWAY_WINDOW_SECRET'}
        # Named for whoever started it (`rust-deep-lanes-tools`, `-permuter-worker`, `-app`): it serves every project of that
        # process, so its projects are listed in Background work instead (lane_status).
        self.owner = lane_status.owner()
        self.process = subprocess.Popen([process_names.rust(exe, LANES_SUBCOMMAND, self.owner), LANES_SUBCOMMAND], stdin=subprocess.PIPE,
                                        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding='utf-8', bufsize=1,
                                        env=environment, creationflags=NO_WINDOW)
        deep_memory.watch(self.process)
        self.lock = threading.Lock()
        self._write_lock = threading.Lock()  # stdin I/O only — never acquired by `_out`, preventing AB-BA pipe deadlocks
        self.ident = 0
        self.turns = {}
        self.frontiers = {}
        self.weight_requests = {}
        self.generations = {}
        self.judge_scores = {}
        self.judge_batches = {}
        self.rss_requests = {}
        self.last_rss_bytes = None
        self._last_rss_check = 0.0
        self._retiring = False
        self.retiring_since = None  # when `retire` stopped new work: a turn still here much later is moved (`recycle_due`)
        self._closing = False
        self.errors = deque(maxlen=12)
        self.closed = False
        self.status_folder = None  # (`<.decomp>/lanes`, known from the first search that names its project)
        threading.Thread(target=self._out, daemon=True, name='rust-lanes-out').start()
        threading.Thread(target=self._err, daemon=True, name='rust-lanes-err').start()

    def _out(self):
        for line in self.process.stdout:
            try:
                event = json.loads(line)
            except ValueError:
                self.errors.append(line.strip()[:300])
                continue
            ident = event.get('ident')
            if event.get('type') in ('frontier', 'weights', 'generate', 'rss', 'judge_score', 'judge_batch'):
                with self.lock:
                    waiting = {'frontier': self.frontiers, 'weights': self.weight_requests,
                               'generate': self.generations, 'rss': self.rss_requests,
                               'judge_score': self.judge_scores, 'judge_batch': self.judge_batches}[event['type']].pop(ident, None)
                    retiring = self._retiring
                if waiting is not None:
                    waiting[1] = event
                    waiting[0].set()
                if retiring:
                    self._check_retire_on_idle()
                continue
            with self.lock:
                turn = self.turns.get(ident)
            if turn is None:
                continue
            if event.get('type') in ('judge', 'records', 'parity'):
                turn.handle_judge_event(event)
            elif event.get('type') == 'ended':
                turn.code = int(event.get('code') or 0)
                rss = event.get('rss_bytes')
                if isinstance(rss, int) and rss > 0:
                    self.last_rss_bytes = rss
                    self._last_rss_check = time.monotonic()
                with self.lock:
                    self.turns.pop(ident, None)
                self._publish()
                turn.close_judge(wait=False)
                turn.ended.set()
                turn.events.put(None)  # (after its `done`; without one the caller reports the turn as stopped unexpectedly)
                self._check_retire_on_idle()
            else:
                turn.events.put(event)
        # The process is gone: every turn and pick waiting on it ends now.
        self.closed = True
        with self.lock:
            turns, self.turns = list(self.turns.values()), {}
            frontiers, self.frontiers = list(self.frontiers.values()), {}
            frontiers += (list(self.weight_requests.values()) + list(self.generations.values())
                          + list(self.judge_scores.values()) + list(self.judge_batches.values()) + list(self.rss_requests.values()))
            self.weight_requests, self.generations, self.judge_scores, self.judge_batches, self.rss_requests = {}, {}, {}, {}, {}
        lane_status.remove(self.status_folder, self.process.pid)
        for turn in turns:
            turn.close_judge(wait=False)
            turn.code = self.process.poll() if self.process.poll() is not None else -1
            turn.ended.set()
            turn.events.put(None)
        for waiting in frontiers:
            waiting[0].set()

    def _err(self):
        for line in self.process.stderr:
            self.errors.append(line.strip()[:300])
        error_reports.rust_stopped('deep-lanes', self.errors, self.process.wait())

    def alive(self):
        return not self.closed and self.process.poll() is None

    def send(self, message):
        payload = json.dumps(message) + '\n'
        try:
            with self._write_lock:
                self.process.stdin.write(payload)
                self.process.stdin.flush()
        except (OSError, ValueError) as error:
            raise Unavailable(f'the Rust lane process is not running ({error})') from error

    def _next(self):
        with self.lock:
            self.ident += 1
            return self.ident

    def _publish(self):
        """Write which projects this process searches for now (lane_status); best effort."""
        with self.lock:
            searches = [{'project': turn.project, 'function': turn.function} for turn in self.turns.values() if turn.project]
            place = self.status_folder
        lane_status.write(place, self.process.pid, self.owner, searches)

    def turn(self, args, *, judge=None, net=None, project=None, function=None, status_folder=None):
        ident = self._next()
        turn = _LaneTurn(self, ident, judge_factory=judge, net=net)
        turn.project, turn.function = project, function
        with self.lock:
            self.turns[ident] = turn
            if status_folder is not None:
                self.status_folder = status_folder
        self._publish()
        message = {'cmd': 'turn', 'ident': ident, 'args': [str(arg) for arg in args]}
        if judge is not None:
            message['host_judge'] = True
        try:
            self.send(message)
        except Unavailable:
            with self.lock:
                self.turns.pop(ident, None)
            self._publish()
            raise
        return turn

    def frontier(self, request, timeout=10.0):
        """The selected indices for a `select_frontier` request, or None (the caller picks in Python)."""
        ident = self._next()
        waiting = [threading.Event(), None]
        with self.lock:
            self.frontiers[ident] = waiting
        try:
            self.send({'cmd': 'frontier', 'ident': ident, 'request': {k: v for k, v in request.items() if k != 'op'}})
        except Unavailable:
            with self.lock:
                self.frontiers.pop(ident, None)
            return None
        if not waiting[0].wait(timeout):
            with self.lock:
                self.frontiers.pop(ident, None)
            return None
        reply = waiting[1] or {}
        indices = reply.get('selected_indices')
        return indices if isinstance(indices, list) else None

    def weights(self, db, profile, focus, timeout=5.0):
        """{family: factor} of `adaptive_repairs.factors` before the promotion cap, or None (the caller weighs in Python)."""
        ident = self._next()
        waiting = [threading.Event(), None]
        with self.lock:
            self.weight_requests[ident] = waiting
        try:
            self.send({'cmd': 'weights', 'ident': ident, 'db': db, 'profile': profile, 'focus': focus})
        except Unavailable:
            with self.lock:
                self.weight_requests.pop(ident, None)
            return None
        if not waiting[0].wait(timeout):
            with self.lock:
                self.weight_requests.pop(ident, None)
            return None
        factors = (waiting[1] or {}).get('factors')
        return factors if isinstance(factors, dict) else None

    def generate(self, request, check=None, timeout=300.0):
        """The lane process's answer to a `generate` request (gateway/src/deep_generate.rs, app/rust_generate.py), or None when
        it is not running or did not answer within `timeout`. `check` is called while waiting and may raise to stop."""
        ident = self._next()
        waiting = [threading.Event(), None]
        with self.lock:
            self.generations[ident] = waiting
        try:
            self.send({'cmd': 'generate', 'ident': ident, 'request': request})
            deadline = time.monotonic() + timeout
            while not waiting[0].wait(.05):
                if check is not None:
                    check()
                if time.monotonic() >= deadline:
                    return None
        except Unavailable:
            return None
        finally:
            with self.lock:
                self.generations.pop(ident, None)
        return waiting[1]

    def adaptive_record(self, db, profile, focus, family, counts):
        """A trial's counts (`POLICY_COLUMNS`), added to the lane process's tables; nothing is answered."""
        try:
            self.send({'cmd': 'adaptive_record', 'db': db, 'profile': profile, 'focus': focus, 'family': family,
                       'counts': [int(count) for count in counts]})
        except Unavailable:
            pass

    def judge_score(self, plan, source, *, detail=False, timeout=120.0):
        """One native verdict from the shared lane process (`judge_score`), or None when unavailable or timed out."""
        ident = self._next()
        waiting = [threading.Event(), None]
        with self.lock:
            self.judge_scores[ident] = waiting
        request = {'cmd': 'judge_score', 'ident': ident, 'plan': plan, 'source': source}
        if detail:
            request['detail'] = True
        try:
            self.send(request)
        except Unavailable:
            with self.lock:
                self.judge_scores.pop(ident, None)
            return None
        if not waiting[0].wait(timeout):
            with self.lock:
                self.judge_scores.pop(ident, None)
            return None
        return waiting[1]

    def judge_batch(self, jobs, *, workers=4, timeout=300.0):
        """List of native verdicts for `jobs` from the shared lane process (`judge_batch`), or None when unavailable/timed out."""
        ident = self._next()
        waiting = [threading.Event(), None]
        with self.lock:
            self.judge_batches[ident] = waiting
        try:
            self.send({'cmd': 'judge_batch', 'ident': ident, 'workers': max(1, int(workers)), 'jobs': jobs})
        except Unavailable:
            with self.lock:
                self.judge_batches.pop(ident, None)
            return None
        if not waiting[0].wait(timeout):
            with self.lock:
                self.judge_batches.pop(ident, None)
            return None
        reply = waiting[1] or {}
        results = reply.get('results')
        return results if isinstance(results, list) else None

    def judge_evict(self, plans):
        """Drop cached native judge plans from the shared lane process after a turn closes; nothing is answered."""
        if not plans:
            return
        try:
            self.send({'cmd': 'judge_evict', 'plans': [str(p) for p in plans]})
        except Unavailable:
            pass

    def idle(self):
        """True when no turns or in-flight RPCs are active on this lane process."""
        with self.lock:
            return not (self.turns or self.frontiers or self.weight_requests or self.generations
                        or self.judge_scores or self.judge_batches or self.rss_requests)

    def rss_bytes(self, *, fresh=False, timeout=1.0):
        """Current resident set size (RSS) of the lane process in bytes, or None if unavailable."""
        if not fresh and self.last_rss_bytes is not None:
            return self.last_rss_bytes
        if not self.alive():
            return None
        ident = self._next()
        waiting = [threading.Event(), None]
        with self.lock:
            self.rss_requests[ident] = waiting
        try:
            self.send({'cmd': 'rss', 'ident': ident})
        except Unavailable:
            with self.lock:
                self.rss_requests.pop(ident, None)
            return None
        if waiting[0].wait(timeout):
            rss = (waiting[1] or {}).get('rss_bytes')
            if isinstance(rss, int) and rss > 0:
                self.last_rss_bytes = rss
                self._last_rss_check = time.monotonic()
                return rss
        else:
            with self.lock:
                self.rss_requests.pop(ident, None)
        rss = _process_rss_bytes(self.process.pid)
        if rss is not None:
            self.last_rss_bytes = rss
            self._last_rss_check = time.monotonic()
        return rss

    def current_rss_bytes(self):
        """Recent RSS reading (from `ended` events or refreshed at most every `RSS_CHECK_INTERVAL` seconds)."""
        if not self.alive():
            return None
        if self.last_rss_bytes is not None and (time.monotonic() - self._last_rss_check) < RSS_CHECK_INTERVAL:
            return self.last_rss_bytes
        return self.rss_bytes(fresh=True, timeout=0.5)

    def rss_over_cap(self):
        """Whether this lane process's RSS exceeds the configured ceiling (`DECOMP_RUST_LANES_MAX_RSS_MB`)."""
        cap = lanes_max_rss_bytes()
        if cap <= 0:
            return False
        rss = self.current_rss_bytes()
        return rss is not None and rss > cap

    def _close_async(self):
        with self.lock:
            if self._closing:
                return
            self._closing = True

        def _finish():
            try:
                self.close()
            finally:
                with _SERVER_LOCK:
                    _RETIRING.discard(self)

        threading.Thread(target=_finish, daemon=True, name='rust-lanes-close').start()

    def retire(self):
        """Stop accepting new work; shut down cleanly once all in-flight turns and requests finish (immediately if idle)."""
        with self.lock:
            self._retiring = True
            if self.retiring_since is None:
                self.retiring_since = time.monotonic()
        if self.idle():
            self._close_async()

    def abandon(self, ident):
        """Stop counting a turn that would not stop: nothing reads it any more, and waiting for it kept a retired process (3 GB,
        four hours) alive for good. Closing the process ends its thread."""
        with self.lock:
            self.turns.pop(ident, None)
        self._check_retire_on_idle()

    def _check_retire_on_idle(self):
        if not self.idle():
            return
        with self.lock:
            retiring = self._retiring
        if retiring:
            self._close_async()
            return
        cap = lanes_max_rss_bytes()
        rss = self.last_rss_bytes
        if cap <= 0 or rss is None or rss <= cap:
            return

        def _retire_over_cap():
            with _SERVER_LOCK:
                if _SERVER.get('server') is not self:
                    return
                _SERVER.pop('server', None)
                _RETIRING.add(self)
            log.info('Recycling idle rust-deep-lanes (pid %s, RSS %.0f MB > %d MB cap).',
                     self.process.pid, rss / (1024 * 1024), max(1, cap // (1024 * 1024)))
            self.retire()

        # Never acquire `_SERVER_LOCK` on the `_out` reader thread: `lane_server()` holds `_SERVER_LOCK` while waiting
        # for `_out` to deliver an `rss` reply.
        threading.Thread(target=_retire_over_cap, daemon=True, name='rust-lanes-retire').start()

    def close(self):
        try:
            self.send({'cmd': 'shutdown'})
            with self._write_lock:
                self.process.stdin.close()
        except (Unavailable, OSError, ValueError):
            pass
        try:
            self.process.wait(STOP_SECONDS * 3)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()
        lane_status.remove(self.status_folder, self.process.pid)


class _LaneTurn:
    """One search in the shared lane process, shaped like `_Child` for `_loop`.

    When `judge_factory` is given (`host_judge: true`), authoritative/declined judge, records and parity requests from Rust are
    handled lazily on a dedicated per-turn worker thread inside this process (reusing the already-loaded `RomNetwork`), so
    `deep-lanes` spawns zero per-function `deep_judge_worker` Python processes."""

    def __init__(self, server, ident, judge_factory=None, net=None):
        self.server, self.ident = server, ident
        self.events, self.errors = queue.Queue(), server.errors
        self.ended = threading.Event()
        self.code = None
        self.project = self.function = None  # (for lane_status: which game this search is for)
        self._judge_factory = judge_factory
        self._judge_net = net
        self._judge_lock = threading.Lock()
        self._judge_queue = None
        self._judge_thread = None
        self._judge_closed = False

    def handle_judge_event(self, event):
        """Queue a `judge`, `records`, or `parity` request onto this turn's lazy worker thread (never blocks `_out`)."""
        with self._judge_lock:
            if self._judge_closed or self._judge_factory is None:
                return
            if self._judge_queue is None:
                self._judge_queue = queue.Queue()
                self._judge_thread = threading.Thread(target=self._run_judge, daemon=True, name=f'rust-lane-judge-{self.ident}')
                self._judge_thread.start()
            self._judge_queue.put(event)

    def close_judge(self, wait=False):
        with self._judge_lock:
            self._judge_closed = True
            q, thread = self._judge_queue, self._judge_thread
            if q is not None:
                q.put(None)
        if wait and thread is not None and thread is not threading.current_thread():
            thread.join(STOP_SECONDS)

    def _send_judge_reply(self, req_id, reply):
        if req_id is None:
            return
        try:
            self.server.send({'cmd': 'judge_reply', 'ident': self.ident, 'req_id': req_id, 'reply': reply})
        except Unavailable:
            pass  # (the lane process already exited)

    def _run_judge(self):
        import inspect
        from contextlib import nullcontext

        from . import trial_bookkeeping
        from .deep_sweep import looking

        judge = None
        families = False
        init_error = None
        view_ctx = looking(self._judge_net) if self._judge_net is not None else nullcontext()
        with view_ctx, trial_bookkeeping.scope():
            while True:
                event = self._judge_queue.get()
                if event is None:
                    break
                kind = event.get('type')
                if judge is None and init_error is None:
                    try:
                        judge = self._judge_factory()
                        try:
                            parameters = inspect.signature(judge).parameters
                            families = 'family' in parameters or any(p.kind is inspect.Parameter.VAR_KEYWORD for p in parameters.values())
                        except (TypeError, ValueError):
                            families = False
                    except Exception as error:  # noqa: BLE001
                        log.exception('host deep judge: failed to initialize for turn %s', self.ident)
                        init_error = f'{type(error).__name__}: {error}'
                if kind == 'parity':
                    if judge is not None and hasattr(judge, 'parity'):
                        try:
                            judge.parity(event.get('source') or '', event.get('native'), event.get('app'))
                        except Exception:  # noqa: BLE001 - advisory
                            log.debug('host deep judge: parity record failed', exc_info=True)
                    continue
                req_id = event.get('req_id')
                if kind == 'records':
                    reply = {'cmd': 'records', 'written': 0}
                    if init_error is not None:
                        reply['error'] = init_error
                    else:
                        try:
                            reply['written'] = judge.records(event.get('items') or [], event.get('bases') or {})
                        except Exception as error:  # noqa: BLE001 - lost advisory rows never end a search
                            log.exception('host deep judge: writing %d records failed', len(event.get('items') or []))
                            reply['error'] = f'{type(error).__name__}: {error}'
                    self._send_judge_reply(req_id, reply)
                    continue
                if kind == 'judge':
                    reply = {'score': None, 'matched': False}
                    if init_error is not None:
                        reply['fatal'] = init_error
                    else:
                        try:
                            source = event.get('source') or ''
                            family = event.get('family')
                            reply.update(judge(source, family=family) if families and family else judge(source))
                        except Exception as error:  # noqa: BLE001 - one candidate's failure never ends the search
                            log.exception('host deep judge: candidate %s failed', req_id)
                            reply['error'] = f'{type(error).__name__}: {error}'
                    self._send_judge_reply(req_id, reply)

    def recycle_due(self):
        """True when this turn should be stopped and carried on in a fresh lane process: its process is over the memory cap and
        this turn has kept it past `DRAIN_SECONDS`. A process over the cap that nothing new asked for is retired here: a long
        turn alone never reaches `lane_server`."""
        server = self.server
        if self.ended.is_set() or not server.alive() or not server.rss_over_cap():
            return False
        if server.retiring_since is None:
            with _SERVER_LOCK:
                current = _SERVER.get('server') is server
                exe = _SERVER.get('exe')
            if current:
                lane_server(exe)
            return False
        return time.monotonic() - server.retiring_since >= DRAIN_SECONDS

    def stop(self):
        try:
            self.server.send({'cmd': 'stop', 'ident': self.ident})
        except Unavailable:
            pass  # (the process is gone: the turn has ended with it)

    def wait(self):
        self.ended.wait()
        self.close_judge(wait=True)
        return self.code

    def end(self):
        if not self.ended.is_set():
            self.stop()
            if not self.ended.wait(STOP_SECONDS * 2):
                # A thread cannot be killed: the turn keeps its thread until it ends or the lane process is restarted (`_server`
                # restarts it once it holds too many such turns). The function's claims are cleared by the caller as before.
                log.warning('A Rust lane turn did not stop within %.0f s; it is left to finish in the lane process.', STOP_SECONDS * 2)
                with _SERVER_LOCK:
                    if _SERVER.get('server') is self.server:
                        _SERVER['abandoned'] = _SERVER.get('abandoned', 0) + 1
                self.server.abandon(self.ident)
        self.close_judge(wait=True)


_SERVER = {}
_RETIRING = set()
_SERVER_LOCK = threading.Lock()
ABANDONED_LIMIT = 4  # hung turns a lane process may hold before the next turn starts a fresh one
DEFAULT_LANES_MAX_RSS_MB = 2048  # recycle `rust-deep-lanes` when idle (or gracefully drain) above 2 GB RSS; 0 disables
RSS_CHECK_INTERVAL = 10.0
DRAIN_SECONDS = 300.0  # how long a turn may keep an over-cap lane process before it is moved to a fresh one


def lanes_max_rss_bytes():
    """Configured RSS cap in bytes for `LaneServer`, or 0 when disabled (`DECOMP_RUST_LANES_MAX_RSS_MB=0|off`)."""
    raw = os.environ.get('DECOMP_RUST_LANES_MAX_RSS_MB', '').strip().lower()
    if not raw:
        return DEFAULT_LANES_MAX_RSS_MB * 1024 * 1024
    if raw in DISABLED:
        return 0
    try:
        mb = float(raw)
    except ValueError:
        return DEFAULT_LANES_MAX_RSS_MB * 1024 * 1024
    return int(mb * 1024 * 1024) if mb > 0 else 0


def _process_rss_bytes(pid):
    """Best-effort OS fallback to read a process's current RSS in bytes (Linux `/proc`, macOS `ps`)."""
    if not pid or pid <= 0:
        return None
    if sys.platform.startswith('linux'):
        try:
            parts = Path(f'/proc/{pid}/statm').read_text(encoding='ascii').split()
            if len(parts) >= 2:
                return int(parts[1]) * os.sysconf('SC_PAGE_SIZE')
        except (OSError, ValueError):
            return None
    if sys.platform == 'darwin':
        try:
            reply = subprocess.run(['ps', '-o', 'rss=', '-p', str(pid)], capture_output=True, text=True,
                                   timeout=1.0, check=False)
            text = reply.stdout.strip()
            if reply.returncode == 0 and text:
                return int(text) * 1024
        except (OSError, subprocess.SubprocessError, ValueError):
            return None
    return None


def lane_server(exe=None):
    """This process's shared `deep-lanes` process, started (or restarted) on demand; None when the gateway has none or it is off."""
    if not lanes_enabled():
        return None
    if exe is None:
        from . import mcp_gateway
        exe = mcp_gateway.program()
        if exe is None:
            return None
    if not _lanes_supported(exe):
        return None
    with _SERVER_LOCK:
        candidate = _SERVER.get('server')
        same = (candidate is not None and candidate.alive() and _SERVER.get('abandoned', 0) < ABANDONED_LIMIT
                and _SERVER.get('exe') == str(exe))
    if same:
        if not candidate.rss_over_cap():
            return candidate
        cap = lanes_max_rss_bytes()
        rss = candidate.last_rss_bytes or 0
        log.info('Retiring rust-deep-lanes (pid %s, RSS %.0f MB > %d MB cap); starting fresh instance.',
                 candidate.process.pid, rss / (1024 * 1024), max(1, cap // (1024 * 1024)))
    old = None
    graceful_retire = False
    with _SERVER_LOCK:
        server = _SERVER.get('server')
        if server is not None and server is not candidate and server.alive() and _SERVER.get('abandoned', 0) < ABANDONED_LIMIT and _SERVER.get('exe') == str(exe):
            return server
        old = server
        graceful_retire = (old is not None and old is candidate and old.alive())
        try:
            server = LaneServer(exe)
        except OSError as error:
            log.warning('The Rust lane process could not start (%s); each search starts its own process.', error)
            return old if graceful_retire else None
        _SERVER.update(server=server, exe=str(exe), abandoned=0)
        if old is not None and graceful_retire:
            _RETIRING.add(old)
    if old is not None:
        if graceful_retire:
            old.retire()
        else:
            # (its live turns, if any, end when it exits: their callers see the turn stop and fall back as for a crash)
            threading.Thread(target=old.close, daemon=True, name='rust-lanes-close').start()
    return server


def close_lane_server():
    with _SERVER_LOCK:
        server = _SERVER.pop('server', None)
        retiring = list(_RETIRING)
        _RETIRING.clear()
        _SERVER.clear()
    if server is not None:
        server.close()
    for old in retiring:
        if old is not server:
            old.close()


def frontier(request):
    """`select_frontier` answered by the shared lane process, or None when there is none (the caller starts `deep-frontier`)."""
    server = lane_server()
    if server is None:
        return None
    return server.frontier(request)


def _start(exe, command, environment, *, judge=None, net=None, slug=None, name=None):
    """The search as a turn of the shared lane process, else in a process of its own."""
    server = lane_server(exe)
    if server is not None:
        use_host = judge is not None and host_judge_enabled() and _host_judge_supported(exe)
        try:
            return server.turn(command[2:], judge=judge if use_host else None, net=net if use_host else None,
                               project=slug, function=name, status_folder=lane_status.folder(net) if net is not None else None)  # (command[0:2]: the program and `deep-permute`)
        except Unavailable as error:
            log.warning('The Rust lane process could not take a search (%s); it runs in its own process.', error)
    return _Child(command, environment)


def _percent(score, n_insns):
    """deep_permuter.Search.metrics' percent: the ordinary score scale, a near miss never rounded up to 100%."""
    if score is None or not n_insns:
        return None
    from .. import scoring
    top = max(1, n_insns) * scoring.PENALTY_INSERTION
    return 100.0 if score == 0 else min(99.9, int(max(0, 100 * (1 - score / top)) * 10) / 10)


def _progress(function_log, event, minutes, variants, start=None, n_insns=None, improvements=0, all_repairs=False):
    """The card's fields, as the Python search reports them: without the starting score and the percentages the card showed
    "— → —" for every Rust search. The rates are the child's own (it compiles on its own threads, which the app's compile
    pool, and so the pass's "compiles/s", never sees)."""
    report = getattr(function_log, 'progress', None)
    if report is None:
        return
    best = event.get('best')
    best = start if best is None else best
    elapsed = float(event.get('elapsed') or 0)
    tested, compiled = int(event.get('tried') or 0), int(event.get('compiled') or 0)
    report({'phase': 'rust search', 'tested': tested, 'compiled': compiled, 'skipped': int(event.get('reused') or 0),
            'starting_score': start, 'starting_percent': _percent(start, n_insns),
            'best_score': best, 'best_percent': _percent(best, n_insns), 'improvements': improvements,
            'candidates_per_second': tested / elapsed if elapsed > 0 else 0.0,
            'compiles_per_second': compiled / elapsed if elapsed > 0 else 0.0,
            'current_family': event.get('family') or '', 'variant_limit': variants,
            'seconds_left': max(0, round(minutes * 60 - elapsed)), 'engine': 'rust', 'all_repairs': all_repairs})


def _acquire(semaphore, function_log):
    """Wait for a child slot, still stoppable: a Stop while queued ends the wait."""
    while not semaphore.acquire(timeout=POLL_SECONDS):
        function_log.check_cancel()


def extend_arguments(exe, function_log, base):
    """The flags that let a verified improvement earn the whole budget again, as the Python search's `_grant` does: the candidates and
    minutes spent reaching it are added back, so a search that keeps improving keeps going and one that stalls ends a full budget after
    its last improvement. `base`: what the caller was given before its first moves. None when there is no base, a caller caps the run
    (`maximum_seconds`: release repairs and maintenance own their budget and get no more, as in the Python search), the gateway is
    older, or `DECOMP_RUST_EXTEND=off`."""
    if not base or getattr(function_log, 'maximum_seconds', None) is not None:
        return []
    if os.environ.get('DECOMP_RUST_EXTEND', '').strip().lower() in DISABLED or not _supports(exe) or not _PROBED.get(str(exe) + '#extend'):
        return []
    minutes, variants = base
    return ['--extend-minutes', f'{float(minutes):g}', '--extend-variants', str(max(1, int(variants)))]


def run(net, slug, name, *arguments, **options):
    """The search's result dict, or raises `Unavailable` (then the Python search runs). Stop raises what `check_cancel` raises.

    The whole turn is a look at the database as it stands (deep_sweep.looking), as the Python search's is: a read of the function in
    the app's engine (`net._function`) first syncs the project's saved-progress folder, and after the child saved an improvement
    that sync validates the project's own manifest, which a game's own labels can fail ("Fix progress/decompdecomp.json ... layout
    entry '.L80001000_overlay_007' needs a name ..."): that error replaced the result of every one of 36 improving runs of a
    benchmark. What a turn changes is marked for the folder's own sync by the progress_dirty triggers."""
    from .deep_sweep import looking
    with looking(net):
        return _run_child(net, slug, name, *arguments, **options)


def _stored(net, slug, name):
    """The function as the database has it, with no sync of the saved-progress folder first (`Network._function`, not the engine's)."""
    return Network._function(net, name, slug)


def _run_child(net, slug, name, minutes, max_variants, function_log, compiler_profiles=1, *, rank_candidates=False, all_repairs=False,
               seed=None, maximum=None, learnt=False, relocated=False, diff_gated=False, base=None):
    """`run` itself. `base`: (minutes, candidates) the caller was given before its first moves; with it, and a gateway that can, a
    verified improvement earns that budget again (`extend_arguments`)."""
    why = _eligible(net, slug, rank_candidates, all_repairs)
    if why:
        raise Unavailable(why, quiet=True)
    exe = program()
    if exe is None:
        raise Unavailable('this build has no Rust search', quiet=True)
    engine = []
    if all_repairs:
        if not _all_repairs_supported(exe):
            raise Unavailable('this gateway has no all-repairs search (--search-profile)', quiet=True)
        engine = _engine_arguments(net, slug, net._function(name, slug))
        if not engine:
            raise Unavailable('the all-repairs search needs the repair library\'s engine, which is not built', quiet=True)
    fn = net._function(name, slug)
    fork = bool(net.fork_slug(slug))
    if fork:
        learnt = relocated = diff_gated = False  # (ROM-mode first phases: they read the ROM's rows and recipes)
    store = net.project_store(fn['project_id'])
    command = [process_names.rust(exe, 'deep-permute', slug), SUBCOMMAND, '--project-db', store.path, '--function', str(fn['id']), '--minutes', f'{minutes:g}',
               '--max-variants', str(int(max_variants)), '--profile', str(int(compiler_profiles))]
    if seed is not None:
        command += ['--seed', str(int(seed))]
    command += extend_arguments(exe, function_log, base)
    # The child owns the loop, the budgets and Stop; the app's own judge (deep_judge_worker, one child per worker) compiles, links
    # and compares, so a match is what the app says is byte-identical and every attempt is written by the code that always did.
    judge_argv = [process_names.python('deep-judge', slug), '-m', 'decompnet.app.deep_judge_worker', '--db', str(net.store.path),
                  '--workspace', str(net.workspace), '--slug', slug, '--function', name]
    if slug in getattr(net, 'links', ()):
        judge_argv.append('--room')  # the judge worker opens the room's link itself: matches and improvements reach the host through it
    if all_repairs:  # every known repair once per function, no random rewriting: the library's profile, as in the Python pass
        command += engine + ['--search-profile', 'all_repairs']
    else:
        found = _engine_arguments(net, slug, fn)
        if not found and not _stand_in_allowed():
            # The stand-in engine (adjacent-statement swaps) judged by the app's Python judge tested nothing in minutes of a real
            # pass: the Python search, with every repair family, is the better use of the budget until the library is built.
            _note_missing_library()
            raise Unavailable("the repair library's search engine is not built", quiet=True)
        command += found
    environment = {key: value for key, value in os.environ.items() if key != 'DECOMP_GATEWAY_WINDOW_SECRET'}
    if maximum is None:  # a maximum-throughput pass that searches one function at a time says so itself (deep_permuter._parallel_or_rust)
        maximum = getattr(getattr(function_log, 'compile_pool', None), 'maximum', False)
    semaphore = slots(maximum)
    _acquire(semaphore, function_log)
    if rank_candidates:
        command += _rank_arguments(net, slug, fn)
    command += ['--workers', str(workers(maximum, _enter()))]
    started = time.monotonic()
    process = native = seeds_folder = None
    state = {'all_repairs': bool(all_repairs), 'tried': 0, 'best': fn['best_score'], 'match': None, 'done': None, 'started': False,
             'start': fn['best_score'], 'n_insns': dict(fn).get('n_insns'), 'limit': int(max_variants), 'budget_s': minutes * 60.0,
             'extensions': 0}
    try:
        function_log.check_cancel()
        native = _native_judge(exe, net, slug, name)
        if fork and native is None:
            # a project-mode function is searched here only with its native objdiff judge: with the app's judge alone the Rust loop would
            # only queue its candidates for the one build of the project's tree, one at a time
            raise Unavailable(getattr(_native_judge, 'why', '') or 'its objdiff judge cannot be planned')
        shared_history = False
        if native is not None:  # the child judges on its own threads; the app's judge above still records whatever could be kept
            command += ['--judge', 'rust', '--judge-plan', native[0]]
            if fork:
                draft = Path(native[1]) / 'draft.c'  # the saved C lives in the project's file, not in the database
                command += ['--draft-source', str(draft)]
            else:
                scope = _records_scope(exe, net, slug, fn)
                if scope:
                    command += ['--records-scope', scope]
                    judge_argv.append('--shared-history')  # the child writes records too: this judge keeps no stale copy of the history
                    shared_history = True
                    if (slug not in getattr(net, 'links', ()) and native_improvements_enabled()
                            and _PROBED.get(str(exe) + '#native_improvements')):
                        try:
                            imp_agent, _ = net.local_agent(f"permuter-{fn['id']}")
                            command += ['--improvement-agent', str(imp_agent.id)]
                        except NetworkError:
                            pass
                if trial_scope := _trial_scope(exe, net, fn):
                    command += ['--trial-scope', trial_scope]
        state['judge'] = 'native' if native is not None else 'app'
        command += ['--judge-argv', json.dumps(judge_argv)]
        seeds = []
        if relocated and _PROBED.get(str(exe) + '#expand'):
            if native is None:
                function_log('The relocated-call-base repair was left out: it needs the native judge\'s rows.')
            elif first := _relocated_seed(net, slug, fn):
                seeds.append(first)
                function_log('Checking relocated source repairs (first, in the Rust search).')
        if diff_gated and _PROBED.get(str(exe) + '#climb'):
            if native is None:
                function_log('The saved-draft and draft-restart repairs were left out: they need the native judge\'s rows.')
            elif drafts := _diff_gated_seeds(net, slug, fn):
                seeds += drafts
                function_log(f'Checking {len(drafts)} saved or machine draft{"s" if len(drafts) != 1 else ""} and their repairs '
                             '(first, in the Rust search).')
        if learnt and _PROBED.get(str(exe) + '#seeds'):
            seeds_folder = tempfile.mkdtemp(prefix='decomp-learnt-')
            learnt_seeds = _learnt_seeds(net, slug, fn, seeds_folder)
            if learnt_seeds:
                seeds += json.loads(learnt_seeds[0].read_text())
                function_log(f'Trying rewrites learnt from earlier matches: {learnt_seeds[1]} (first, in the Rust search).')
        if seeds:
            seeds_folder = seeds_folder or tempfile.mkdtemp(prefix='decomp-learnt-')
            path = Path(seeds_folder) / 'seed-candidates.json'
            path.write_text(json.dumps(seeds))
            command += ['--seed-candidates', str(path)]
        def make_judge():
            from .deep_judge_worker import NetJudge
            return NetJudge(net, slug, name, shared_history=shared_history)

        while True:
            process = _start(exe, command, environment, judge=make_judge, net=net, slug=slug, name=name)
            _loop(process, process.events, process.errors, state, function_log, minutes, max_variants, started,
                  on_improved=lambda _event: _on_native_improved(net, slug, fn['id']))
            if not _carry_on(command, state, started):
                break
            process.end()
            process = None
            if native is not None:  # a fresh stage: a turn that would not stop may still be writing in the old one
                shutil.rmtree(native[1], ignore_errors=True)
                native = _native_judge(exe, net, slug, name)
                if native is None:
                    break  # (no judge to carry on with: the result is what the search had)
                command[command.index('--judge-plan') + 1] = native[0]
                if fork:
                    command[command.index('--draft-source') + 1] = str(Path(native[1]) / 'draft.c')
        result = _result(net, slug, name, fn, state, function_log, started)
        _room_note(net, slug, name, fn, result, function_log)
        return result
    except Unavailable as error:
        error.tested = max(error.tested, state['tried'])
        error.seconds = max(error.seconds, time.monotonic() - started)
        raise
    finally:
        try:
            if process is not None:
                process.end()
        finally:
            if native is not None:
                shutil.rmtree(native[1], ignore_errors=True)
            if seeds_folder is not None:
                shutil.rmtree(seeds_folder, ignore_errors=True)
            _clear_claims(net, fn)
            _leave()
            semaphore.release()


def _carry_on(command, state, started):
    """After a turn that was stopped to leave an over-cap lane process: point `command` at what is left of the budget and keep
    what was counted. False when the turn ended for any other reason, or nothing is left."""
    if not state.pop('recycle', False) or state['done'].get('reason') != 'stopped':
        return False  # (it matched, or finished on its own, while the stop was on its way)
    elapsed = time.monotonic() - started
    minutes, variants = (state['budget_s'] - elapsed) / 60, state['limit'] - state['tried']
    if minutes <= 0 or variants <= 0:
        return False
    command[command.index('--minutes') + 1] = f'{minutes:g}'
    command[command.index('--max-variants') + 1] = str(int(variants))
    state.update(done=None, earlier_tried=state['tried'], earlier_seconds=elapsed)
    return True


def _waiting(function_log, state, quiet, minutes, variants, started):
    """The card while the child is silent: it kept the phase before the search (often the Python checks' "checking baseline"),
    and three searches that hung for three minutes looked frozen there."""
    report = getattr(function_log, 'progress', None)
    if report is not None:
        report({'phase': 'rust search · waiting', 'current_family': f'no report for {quiet:.0f} s', 'tested': state['tried'],
                'variant_limit': variants, 'seconds_left': max(0, round(started + minutes * 60 - time.monotonic())), 'engine': 'rust',
                'all_repairs': state.get('all_repairs', False)})


def _hung(function_log, errors, state, quiet):
    """What a child that ran past its grace said last, in the function's log and the app's: the stop alone said nothing about
    whether it waited on a compile, the database or a lock."""
    tail = '; '.join(errors) or 'no output on stderr'
    function_log(f"Rust search stopped after {quiet:.0f} s without a report ({state['tried']:,} tried). Its last output: {tail}")
    log.warning('A Rust deep search hung (%.0f s without a report, %s tried) and was stopped. Its last output: %s', quiet, state['tried'], tail)
    report = getattr(function_log, 'progress', None)
    if report is not None:
        report({'phase': 'rust search stopped', 'current_family': f'hung: no report for {quiet:.0f} s', 'engine': 'rust'})


def _on_native_improved(net, slug, function_id):
    """Advisory hook when Rust commits a non-matching improvement directly in SQLite: notify cascades without blocking search."""
    try:
        net.on_improvement(net.project_row(slug, sync=False), function_id)
    except Exception:  # noqa: BLE001 - advisory hook must never interrupt a search
        log.debug('rust permuter: on_improvement hook failed for %s (%s)', slug, function_id, exc_info=True)


def _loop(process, events, errors, state, function_log, minutes, max_variants, started, *, on_improved=None):
    """Read the child's reports until it says `done`, the budget plus grace runs out, or Stop. The budget is what the child says it has now
    (`state['budget_s']`, `state['limit']`): a verified improvement earns the whole budget again (extend_arguments), and neither the card
    nor the deadline here may keep showing the budget the search started with."""
    state.setdefault('budget_s', minutes * 60.0)
    state.setdefault('limit', int(max_variants))
    last_line = 0.0
    last_event = time.monotonic()
    checked = last_event
    recycling = None  # when this turn was asked to stop so that it can move to a fresh lane process
    while True:
        try:
            function_log.check_cancel()
        except BaseException:
            process.stop()  # (Stop: the child saves what it verified, then says done; `end` waits for that)
            raise
        now = time.monotonic()
        if recycling is None and now - checked >= RSS_CHECK_INTERVAL:
            checked = now
            due = getattr(process, 'recycle_due', None)
            if due is not None and due() and state['done'] is None:
                recycling = now
                state['recycle'] = True
                function_log('The Rust search process is over its memory limit; this search moves to a fresh one.')
                process.stop()
        if recycling is not None and now - recycling > STOP_SECONDS * 2 and state['done'] is None:
            state['done'] = {'reason': 'stopped'}  # it would not stop: `end` abandons it and the process is closed
            return
        if now > started + state['budget_s'] + GRACE_SECONDS:
            _hung(function_log, errors, state, now - last_event)
            raise NetworkError(f"The Rust search ran {GRACE_SECONDS:.0f} seconds past its {state['budget_s'] / 60:g}-minute budget and was stopped. "
                               'Its verified improvements are saved; start the search again to continue.')
        try:
            event = events.get(timeout=POLL_SECONDS)
        except queue.Empty:
            quiet = time.monotonic() - last_event
            if quiet >= QUIET_SECONDS:
                _waiting(function_log, state, quiet, state['budget_s'] / 60, state['limit'], started)
                if time.monotonic() - last_line >= PROGRESS_LINE_SECONDS:
                    last_line = time.monotonic()
                    function_log(f"Rust search: no report for {quiet:.0f} s ({state['tried']:,} tried so far); its compiles or "
                                 'database writes are slow, or it is stuck.')
            continue
        last_event = time.monotonic()
        if event is None:  # stdout closed: the child is gone
            if state['done'] is None:
                code = process.wait()
                tail = '; '.join(errors) or 'no output'
                if limits.killed_for_memory(code):
                    # not Unavailable: the Python search would make the same candidates again
                    raise NetworkError('The search process was stopped for using too much memory (the Deep Permuter may use '
                                       'half of this computer\'s). This function was not finished; the others carry on.')
                raise Unavailable(f'the Rust search stopped unexpectedly (exit {code}: {tail})')
            return
        kind = event.get('type')
        if kind == 'start':
            state['started'] = True
            line, warning = _describe_start(event, state.get('judge'))
            function_log(line)
            if warning:
                function_log(warning)
                if warning not in _WARNED:  # the application log says it once per process, not once per function
                    _WARNED.add(warning)
                    log.warning(warning)
        elif kind == 'progress':
            if event.get('limit') is not None:  # the budget as it stands now (it grows with each verified improvement)
                state['limit'] = state.get('earlier_tried', 0) + int(event['limit'])
            if event.get('budget_s') is not None:
                state['budget_s'] = state.get('earlier_seconds', 0.0) + float(event['budget_s'])
            if event.get('tried'):
                state['tried'] = state.get('earlier_tried', 0) + int(event['tried'])
            if event.get('best') is not None:
                if state['best'] is not None and event['best'] < state['best']:
                    state['improvements'] = state.get('improvements', 0) + 1
                state['best'] = event['best']
            _progress(function_log, event, state['budget_s'] / 60, state['limit'], state.get('start'), state.get('n_insns'), state.get('improvements', 0),
                      state.get('all_repairs', False))
            now = time.monotonic()
            if now - last_line >= PROGRESS_LINE_SECONDS:
                last_line = now
                function_log(f"Rust search: {state['tried']:,} tried, best {event.get('best')}, {event.get('family') or 'starting'}.")
        elif kind == 'extended':
            state['extensions'] = int(event.get('extensions') or state['extensions'])
            if event.get('limit'):
                state['limit'] = state.get('earlier_tried', 0) + int(event['limit'])
            if event.get('budget_s'):
                state['budget_s'] = state.get('earlier_seconds', 0.0) + float(event['budget_s'])
            function_log(f"Budget extended after an improvement (best {event.get('best')}): up to {state['limit']:,} candidates, "
                         f"{float(event.get('added_s') or 0):.0f} more seconds (extension {state['extensions']}).")
        elif kind == 'improved':
            if on_improved is not None:
                on_improved(event)
        elif kind == 'match':
            state['match'] = event
        elif kind == 'done':
            state['done'] = event
            if event.get('tried'):
                state['tried'] = state.get('earlier_tried', 0) + int(event['tried'])
            state['reused'] = int(event.get('reused') or 0)
            state['extensions'] = int(event.get('extensions') or state['extensions'])
            state['extra_variants'] = int(event.get('extra_variants') or 0)
            if event.get('best') is not None:
                state['best'] = event['best']
            return


def _result(net, slug, name, before, state, function_log, started):
    done = state['done']
    from .deep_judge_worker import SEARCH_LIMIT
    limit = None
    if done.get('reason') == 'error' and str(done.get('message') or '').startswith(SEARCH_LIMIT):
        # the judge reached the end of the search (an exact compiler pair waiting for approval): a result, not a failure
        limit = done['message'][len(SEARCH_LIMIT):]
        done = {**done, 'reason': 'stopped'}
    if done.get('reason') == 'error' or done.get('reason') not in REASONS:
        raise Unavailable(f"the Rust search failed: {done.get('message') or done.get('reason') or 'no reason given'}", tested=state['tried'])
    try:
        current = _stored(net, slug, name)
    except NetworkError as error:  # the child already saved what it verified: its own counts still make the result
        function_log(f"Warning: the function's saved state could not be read after the search ({error}); the result is the search's own.")
        current = {'status': 'open', 'best_score': state['best'] if state['best'] is not None else before['best_score']}
    matched = current['status'] == 'matched'
    in_room = slug in getattr(net, 'links', ())
    if done['reason'] == 'match' and not matched and state['match'] and in_room:
        # The judge worker already sent the exact candidate to the host (deep_room.submit), which verifies it on its own ROM and
        # tells every member; sending it again here would only make the host verify it twice.
        function_log('The match was sent to the room host for verification; it counts when the host confirms it.')
    elif done['reason'] == 'match' and not matched and state['match']:
        matched = _rejudge(net, slug, name, before, state['match'])
        try:
            current = _stored(net, slug, name)
        except NetworkError:
            pass
    reason = limit or REASONS[done['reason']]
    function_log(f"{reason}: {state['tried']:,} candidates tested by the Rust search. Verified improvements are saved immediately.")
    return {'function': name, 'reason': reason if not matched else 'Matched', 'tested': state['tried'], 'skipped': state.get('reused', 0), 'rejected': 0,
            'refinement_rounds': 0, 'matched': matched or current['status'] == 'matched', 'engine': 'rust',
            'starting_score': before['best_score'], 'best_score': current['best_score'],
            'improvements': int(current['best_score'] is not None and (before['best_score'] is None or current['best_score'] < before['best_score'])),
            'elapsed': round(time.monotonic() - started, 1),
            # what the budget grew by (the Python search's own result carries the same two keys)
            'extensions': int(state.get('extensions') or 0), 'extra_variants': int(state.get('extra_variants') or 0)}


def _room_note(net, slug, name, fn, result, function_log):
    """A search of a room's function ends with one note to the host, as the Python search's does (`deep_permuter._run`): what the turn
    did, so the room's feed has one line per turn. Advisory: a host that cannot be reached never changes the search's result."""
    link = getattr(net, 'links', {}).get(slug)
    if link is None or not result.get('tested'):
        return
    from . import deep_room
    if deep_room.offline(link):
        return
    text = (f"Deep permuter: score {result.get('starting_score')} → {result.get('best_score')}; "
            f"{result.get('improvements', 0)} improvements; {result.get('tested', 0)} candidates tested; "
            f"{result.get('skipped', 0)} cached skips; {result.get('rejected', 0)} rejected; "
            f"{round(result.get('elapsed') or 0)}s elapsed. {result.get('reason')}.")
    try:
        agent, _ = net.local_agent(f"permuter-{fn['id']}")
        link.call('/collab/note', agent, function=name, text=text, score_before=result.get('starting_score'),
                  score_after=result.get('best_score'))
    except NetworkError as error:
        function_log(f'The room host could not take the turn note: {error}')


def _rejudge(net, slug, name, fn, match):
    """A match the child reported but the database does not show yet: the app's own judge decides, never the child's word."""
    source = match.get('source')
    if not isinstance(source, str) or not source.strip():
        return False
    agent, _ = net.local_agent(f"permuter-{fn['id']}")
    try:
        verdict = net.attempt(agent, name, source, slug)
    except NetworkError as error:
        log.warning('The judge could not take the Rust search\'s match for %s: %s', name, error)
        return False
    matched = bool(verdict.get('exact') or verdict.get('new_match') or _stored(net, slug, name)['status'] == 'matched')
    from . import judge_parity
    judge_parity.record(net, slug=slug, function=name, native=0, app=0 if matched else verdict.get('score'), source=source,
                        origin='match')
    return matched


def _clear_claims(net, fn):
    """The Python search holds nothing exclusive either (permuter agents are nonexclusive), but an older lease left by a child that
    was killed must not keep agents off the function."""
    try:
        agent, _ = net.local_agent(f"permuter-{fn['id']}")
        with net.project_store(fn['project_id']).tx() as db:
            permuter_claims.clear(db, agent_ids={agent.id})
    except Exception:  # noqa: BLE001 - cleaning up must never replace the search's own outcome
        log.debug('could not clear the Rust search\'s claims for function %s', fn['id'], exc_info=True)


def remaining(minutes, max_variants, error):
    """What the Python search gets after a Rust attempt that spent some of the budget (never less than one minute and one candidate)."""
    if not error.tested and error.seconds < 1:
        return minutes, max_variants  # nothing spent: the very values the caller was given (the pass's records key on them)
    return max(1.0, round(minutes - error.seconds / 60, 2)), max(1, max_variants - error.tested)
