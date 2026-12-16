"""app/rust_permuter.py: a deep search of one function in a Rust child process, with the Python search as the fallback.

The child here is a small script that speaks the protocol (`decomp-mcp-gateway deep-permute`'s side is built separately), so what
is tested is the supervisor: progress relay, a match judged by the app, Stop, a crash, a hang, bounded parallelism, and every way
the Rust search is unavailable."""
import contextlib
import json
import os
import stat
import sys
import threading
import time
import types

import pytest

from decompnet.app import deep_permuter, rust_permuter
from decompnet.app.engine import RomNetwork
from decompnet.network import NetworkError

CHILD = r'''#!{python}
import json, os, sys, time
args = sys.argv[1:]
if args[:1] != ["deep-permute"]:
    sys.exit(2)
if "--help" in args:
    print(("usage: deep-permute --project-db PATH --function ID --minutes F --max-variants N --profile N [--seed N]"
           + (" [--judge rust --judge-plan FILE" + (" [--records-scope HASH]" if os.environ.get("FAKE_RECORDS") else "")
                                                     + (" [--trial-scope HASH]" if os.environ.get("FAKE_TRIALS") else "") + "]"
              if os.environ.get("FAKE_NATIVE") else "")
           + (" [--search-profile default|all_repairs]" if os.environ.get("FAKE_ALL_REPAIRS") else "")
           + (" [--seed-candidates FILE]" if os.environ.get("FAKE_SEEDS") else "")
           + (" [--rank-immediates 0x..]" if os.environ.get("FAKE_RANK") else "")
           + (" [--extend-minutes F --extend-variants N]" if os.environ.get("FAKE_EXTEND") else "")
           + (" [--draft-source FILE]\njudge plans: mips, arm, objdiff" if os.environ.get("FAKE_OBJDIFF") else "")
           + (" (of {{family, source, expand?}})" if os.environ.get("FAKE_EXPAND") else "")
           + (" (expand: {{call, args, limit, climb?}})" if os.environ.get("FAKE_CLIMB") else "")) if not os.environ.get("FAKE_NO_HELP") else "usage: nothing")
    sys.exit(0)
folder = os.environ["FAKE_DIR"]
mode = os.environ.get("FAKE_MODE", "budget")
def emit(**event):
    print(json.dumps(event), flush=True)
with open(os.path.join(folder, "args.json"), "w") as out:
    json.dump(args, out)
if "--seed-candidates" in args:
    with open(args[args.index("--seed-candidates") + 1]) as given, open(os.path.join(folder, "seeds.json"), "w") as out:
        out.write(given.read())
running = os.path.join(folder, "running")
os.makedirs(running, exist_ok=True)
mark = os.path.join(running, str(os.getpid()))
open(mark, "w").close()
with open(os.path.join(folder, "peak.log"), "a") as out:
    out.write(str(len(os.listdir(running))) + "\n")
try:
    emit(type="start", engine=os.environ.get("FAKE_ENGINE", "rust-search"), workers=4,
         engine_fallback=os.environ.get("FAKE_ENGINE_FALLBACK"))
    if mode == "crash":
        sys.stderr.write("boom: out of memory\n"); sys.stderr.flush()
        emit(type="progress", tried=7, compiled=5, best=40, elapsed=0.1, family="x")
        sys.exit(3)
    if mode == "garbage":
        print("not json", flush=True)
    emit(type="progress", tried=3, compiled=2, best=30, elapsed=0.1, family="reorder")
    if mode in ("hang", "stoppable"):
        emit(type="progress", tried=4, compiled=3, best=30, elapsed=0.2, family="reorder")
        for line in sys.stdin:
            if json.loads(line).get("cmd") == "stop":
                open(os.path.join(folder, "stopped.flag"), "w").close()
                if mode == "stoppable":
                    emit(type="done", reason="stopped", tried=4, best=30)
                    sys.exit(0)
        sys.exit(0)
    if mode == "silent":
        time.sleep(30)
    time.sleep(float(os.environ.get("FAKE_SECONDS", "0")))
    if mode == "extend":
        # an improvement earns the budget again: 3 more candidates and 60 more seconds, as the Python search's _grant does
        base = int(args[args.index("--max-variants") + 1])
        emit(type="progress", tried=3, compiled=3, best=30, elapsed=1.0, family="reorder", limit=base, budget_s=60.0, extensions=0)
        emit(type="extended", extensions=1, best=20, limit=base + 3, extra_variants=3, budget_s=121.0, added_s=60.0)
        emit(type="progress", tried=5, compiled=5, best=20, elapsed=2.0, family="reorder", limit=base + 3, budget_s=121.0, extensions=1)
        emit(type="done", reason="budget", tried=15, best=20, extensions=1, extra_variants=3, budget_s=121.0)
        sys.exit(0)
    if mode == "match":
        emit(type="match", source="int f0(void) {{ return 0; }}", family="reorder")
        emit(type="done", reason="match", tried=9, best=0)
    elif mode == "error":
        emit(type="done", reason="error", tried=2, best=50, message=os.environ.get("FAKE_MESSAGE", "no compiler"))
    else:
        emit(type="done", reason="budget", tried=12, best=30)
finally:
    try:
        os.remove(mark)
    except OSError:
        pass
'''


class Log:
    def __init__(self):
        self.lines, self.updates, self.cancelled = [], [], False

    def __call__(self, line):
        self.lines.append(line)

    def check_cancel(self):
        if self.cancelled:
            raise RuntimeError('cancelled')

    def progress(self, value):
        self.updates.append(value)
        if getattr(self, 'cancel_on_progress', False):
            self.cancelled = True


@pytest.fixture
def child(tmp_path, monkeypatch):
    script = tmp_path / 'deep-permute-fake'
    script.write_text(CHILD.format(python=sys.executable))
    script.chmod(script.stat().st_mode | stat.S_IXUSR)
    folder = tmp_path / 'fake'
    folder.mkdir()
    monkeypatch.setenv('FAKE_DIR', str(folder))
    monkeypatch.setenv('DECOMP_MCP_GATEWAY', str(script))
    monkeypatch.setenv('DECOMP_RUST_PERMUTER', 'on')
    monkeypatch.setenv('DECOMP_RUST_STAND_IN', '1')  # the fake child stands in without the library (real passes go to Python)
    monkeypatch.setenv('DECOMP_RUST_PREPASS', 'off')  # (the first moves have their own tests below: here the child is what is observed)
    monkeypatch.delenv('DECOMP_RUST_PERMUTER_CHILDREN', raising=False)
    rust_permuter._reset_slots()
    rust_permuter._PROBED.clear()
    yield folder
    rust_permuter._reset_slots()


@pytest.fixture
def net(tmp_path):
    network = RomNetwork(tmp_path / 'db.sqlite', tmp_path)
    with network.store.tx() as db:
        pid = db.execute('INSERT INTO projects(slug,name,arch,root,config) VALUES(?,?,?,?,?)',
                         ('game', 'Example', 'mips', str(tmp_path), json.dumps({'platform': 'n64'}))).lastrowid
        db.execute('INSERT INTO functions(project_id,name,status,size,vram,best_source,best_score) VALUES(?,?,?,?,?,?,?)',
                   (pid, 'f0', 'open', 16, 0x80001000, 'int f0(void) { return 1; }', 50))
    return network


def run(net, log=None, minutes=0.05, variants=100, **options):
    return rust_permuter.run(net, 'game', 'f0', minutes, variants, log or Log(), **options)


def test_progress_and_the_result_reach_the_same_log_the_python_search_uses(net, child):
    log = Log()
    result = run(net, log, compiler_profiles=2)
    assert result['engine'] == 'rust' and result['tested'] == 12 and result['matched'] is False
    assert result['reason'] == 'Time or candidate limit reached' and result['starting_score'] == 50
    assert log.updates[0]['phase'] == 'rust search' and log.updates[0]['tested'] == 3 and log.updates[0]['current_family'] == 'reorder'
    assert log.updates[0]['variant_limit'] == 100 and 0 <= log.updates[0]['seconds_left'] <= 3
    assert any(line.startswith('Search engine: Rust') for line in log.lines)
    arguments = json.loads((child / 'args.json').read_text())
    assert arguments[0] == 'deep-permute' and arguments[arguments.index('--profile') + 1] == '2'
    assert arguments[arguments.index('--max-variants') + 1] == '100'
    assert arguments[arguments.index('--project-db') + 1] == net.project_store('game').path
    assert arguments[arguments.index('--function') + 1] == str(net._function('f0', 'game')['id'])
    judge = json.loads(arguments[arguments.index('--judge-argv') + 1])  # the app's own judge, one child per worker
    assert judge[1:3] == ['-m', 'decompnet.app.deep_judge_worker']
    assert judge[judge.index('--db') + 1] == str(net.store.path) and judge[judge.index('--workspace') + 1] == str(net.workspace)
    assert judge[judge.index('--slug') + 1] == 'game' and judge[judge.index('--function') + 1] == 'f0'


def test_the_child_gets_the_search_engine_library_and_what_it_reads_about_the_function(net, child, monkeypatch, tmp_path):
    from decompnet.app import native_library
    library = tmp_path / 'libdecomprepair_core.dylib'
    library.write_bytes(b'lib')
    monkeypatch.setattr(native_library, 'engine_library', lambda *a: library)
    run(net, Log())
    arguments = json.loads((child / 'args.json').read_text())
    assert arguments[arguments.index('--engine-lib') + 1] == str(library)
    context = json.loads(arguments[arguments.index('--engine-config') + 1])
    assert context['arch'] == net.project_row('game')['arch']


def test_the_engine_learns_from_outputs_only_when_asked_to(net, child, monkeypatch, tmp_path):
    from decompnet.app import native_library
    library = tmp_path / 'libdecomprepair_core.dylib'
    library.write_bytes(b'lib')
    monkeypatch.setattr(native_library, 'engine_library', lambda *a: library)
    monkeypatch.delenv('DECOMP_RUST_FEEDBACK', raising=False)
    run(net, Log())
    off = json.loads(json.loads((child / 'args.json').read_text())[json.loads((child / 'args.json').read_text()).index('--engine-config') + 1])
    assert 'feedback' not in off
    monkeypatch.setenv('DECOMP_RUST_FEEDBACK', 'on')
    run(net, Log())
    arguments = json.loads((child / 'args.json').read_text())
    assert json.loads(arguments[arguments.index('--engine-config') + 1])['feedback'] is True


def test_the_engine_gets_the_context_the_python_search_gives_its_repairs(net, monkeypatch):
    """Float words, the callees' matched C, the jump tables and the compiler flags, with the arch, header and assembly."""
    from decompnet import project
    from decompnet.app import capture_followup_repairs, draft_repairs, float_literal_words, switch_tables
    monkeypatch.setattr(float_literal_words, 'read', lambda net_, proj, fn: {'D_80001234': 0x3F800000})
    monkeypatch.setattr(capture_followup_repairs, 'callee_evidence', lambda net_, proj, fn, source: 'int g(int a);')
    monkeypatch.setattr(draft_repairs, 'capture_followup_repairs', capture_followup_repairs)
    monkeypatch.setattr(switch_tables, 'read', lambda net_, proj, fn: [(0x8000, (1, 2, 2))])
    monkeypatch.setattr(project, 'compiler_for', lambda cfg, vram, fn: {'flags': ['-O2', '-g0']})
    context = rust_permuter.engine_context(net, 'game', net._function('f0', 'game'))
    assert context['flags'] == ['-O2', '-g0'] and context['words'] == {'D_80001234': 0x3F800000}
    assert context['callees'] == 'int g(int a);' and context['tables'] == [[0x8000, [1, 2, 2]]]
    assert context['arch'] == 'mips'
    json.dumps(context)  # what goes on the command line


def test_the_engine_gets_the_functions_saved_layouts_to_borrow(net, monkeypatch):
    """`layout_frontiers.saved` (the function's earlier attempts) is the engine's `layouts`: a structural change that helped is tried
    again in those layouts. A function with none sends no key; an imported build sends none."""
    from decompnet.app import layout_frontiers
    monkeypatch.setattr(layout_frontiers, 'saved', lambda net_, proj, fn, source, header='': ['int f0(void) {\n    return 1;\n}', 'int f0(void) { return 1; }'])
    fn = net._function('f0', 'game')
    assert rust_permuter.engine_context(net, 'game', fn)['layouts'] == ['int f0(void) {\n    return 1;\n}', 'int f0(void) { return 1; }']
    monkeypatch.setattr(layout_frontiers, 'saved', lambda *a, **k: [])
    assert 'layouts' not in rust_permuter.engine_context(net, 'game', fn)
    monkeypatch.setattr(net, 'fork_slug', lambda slug: True)
    monkeypatch.setattr(layout_frontiers, 'saved', lambda *a, **k: pytest.fail('imported builds keep no layouts'))
    assert 'layouts' not in rust_permuter.engine_context(net, 'game', fn)


def test_the_header_is_read_from_the_row_the_network_returns(net, monkeypatch, caplog):
    """`net._context` returns a sqlite3.Row, which has no `.get`: reading the header that way failed on a real network and the engine
    ran with no header or asm (found running the real search; a dict-shaped fake hid it)."""
    import sqlite3
    db = sqlite3.connect(':memory:')
    db.row_factory = sqlite3.Row
    row = db.execute("SELECT 'int helper(int);' AS header").fetchone()
    monkeypatch.setattr(net, '_context', lambda project_id, unit: row)
    with caplog.at_level('WARNING'):
        context = rust_permuter.engine_context(net, 'game', net._function('f0', 'game'))
    assert context['header'] == 'int helper(int);'
    assert not [record for record in caplog.records if '(header)' in record.getMessage()]


def test_a_piece_of_context_that_cannot_be_read_is_left_out_not_the_rest(net, monkeypatch, caplog):
    from decompnet import project
    from decompnet.app import float_literal_words, switch_tables

    def broken(*args):
        raise RuntimeError('no symbols')

    monkeypatch.setattr(float_literal_words, 'read', broken)
    monkeypatch.setattr(switch_tables, 'read', lambda net_, proj, fn: [(0x10, (3,))])
    monkeypatch.setattr(project, 'compiler_for', lambda cfg, vram, fn: {'flags': ['-O1']})
    with caplog.at_level('WARNING'):
        context = rust_permuter.engine_context(net, 'game', net._function('f0', 'game'))
    assert 'words' not in context and context['flags'] == ['-O1'] and context['tables'] == [[0x10, [3]]]
    assert any('words' in record.getMessage() and 'no symbols' in record.getMessage() for record in caplog.records)


def test_an_imported_build_sends_no_words_or_flags(net, monkeypatch):
    from decompnet.app import float_literal_words
    monkeypatch.setattr(net, 'fork_slug', lambda slug: True)
    monkeypatch.setattr(float_literal_words, 'read', lambda *a: pytest.fail('imported builds have no ROM words'))
    context = rust_permuter.engine_context(net, 'game', net._function('f0', 'game'))
    assert 'words' not in context and 'flags' not in context


def test_without_the_built_library_the_child_is_not_given_an_engine(net, child, monkeypatch):
    from decompnet.app import native_library
    monkeypatch.setattr(native_library, 'engine_library', lambda *a: None)
    run(net, Log())
    arguments = json.loads((child / 'args.json').read_text())
    assert '--engine-lib' not in arguments and '--engine-config' not in arguments


def test_a_match_is_judged_by_the_app_and_never_taken_on_the_childs_word(net, child, monkeypatch):
    monkeypatch.setenv('FAKE_MODE', 'match')
    judged = []

    def attempt(agent, name, source, project=None):
        judged.append((name, source))
        with net.store.tx() as db:
            db.execute("UPDATE functions SET status='matched', best_score=0 WHERE name=?", (name,))
        return {'exact': True}

    monkeypatch.setattr(net, 'attempt', attempt)
    result = run(net)
    assert judged == [('f0', 'int f0(void) { return 0; }')]
    assert result['matched'] is True and result['reason'] == 'Matched' and result['best_score'] == 0


def test_a_match_the_judge_refuses_is_not_a_match(net, child, monkeypatch):
    monkeypatch.setenv('FAKE_MODE', 'match')
    monkeypatch.setattr(net, 'attempt', lambda *a, **k: {'exact': False})
    assert run(net)['matched'] is False


def test_stop_asks_the_child_to_finish_and_waits_for_it(net, child, monkeypatch):
    monkeypatch.setenv('FAKE_MODE', 'stoppable')
    log = Log()
    log.cancel_on_progress = True
    with pytest.raises(RuntimeError, match='cancelled'):
        run(net, log)
    assert (child / 'stopped.flag').exists()  # the child heard `stop` and was given the time to say done
    assert list((child / 'running').iterdir()) == []  # and left cleanly


def test_a_child_that_ignores_stop_is_terminated(net, child, monkeypatch):
    monkeypatch.setenv('FAKE_MODE', 'silent')
    monkeypatch.setattr(rust_permuter, 'STOP_SECONDS', 0.3)
    log = Log()
    threading.Timer(0.8, lambda: setattr(log, 'cancelled', True)).start()
    started = time.monotonic()
    with pytest.raises(RuntimeError, match='cancelled'):
        run(net, log)
    assert time.monotonic() - started < 10


def test_a_crash_is_reported_with_what_it_said_and_what_it_had_spent(net, child, monkeypatch):
    monkeypatch.setenv('FAKE_MODE', 'crash')
    with pytest.raises(rust_permuter.Unavailable) as error:
        run(net, minutes=1, variants=50)
    assert 'exit 3' in str(error.value) and 'out of memory' in str(error.value)
    assert error.value.tested == 7 and rust_permuter.remaining(1, 50, error.value)[1] == 43


def test_an_error_from_the_child_falls_back(net, child, monkeypatch):
    monkeypatch.setenv('FAKE_MODE', 'error')
    with pytest.raises(rust_permuter.Unavailable, match='no compiler'):
        run(net)


def test_a_judge_that_reached_the_end_of_the_search_ends_it_with_its_words(net, child, monkeypatch):
    """An exact compiler pair waiting for approval (deep_profiles.probe raises SearchLimit in the judge) ends the Rust search with
    that sentence as its result, as the Python search's does: an error report showed it logged as a crashed candidate instead."""
    from decompnet.app.deep_judge_worker import SEARCH_LIMIT
    said = 'Exact match found with gcc -O2; it waits for your approval as a compiler suggestion on the project page'
    monkeypatch.setenv('FAKE_MODE', 'error')
    monkeypatch.setenv('FAKE_MESSAGE', SEARCH_LIMIT + said)
    log = Log()
    result = run(net, log)
    assert result['reason'] == said and result['matched'] is False and result['tested'] == 2
    assert any(line.startswith(said) for line in log.lines)


def test_lines_that_are_not_the_protocol_are_ignored(net, child, monkeypatch):
    monkeypatch.setenv('FAKE_MODE', 'garbage')
    assert run(net)['tested'] == 12


def test_a_hung_child_is_ended_and_reported(net, child, monkeypatch):
    monkeypatch.setenv('FAKE_MODE', 'hang')
    monkeypatch.setattr(rust_permuter, 'GRACE_SECONDS', 0.2)
    monkeypatch.setattr(rust_permuter, 'STOP_SECONDS', 0.5)
    with pytest.raises(NetworkError, match='past its'):
        run(net, minutes=0.005)
    for mark in (child / 'running').iterdir():  # (a terminated script leaves its marker: what matters is that it is gone)
        with pytest.raises(ProcessLookupError):
            os.kill(int(mark.name), 0)


def test_children_are_bounded_and_every_function_finishes(net, child, monkeypatch):
    monkeypatch.setenv('DECOMP_RUST_PERMUTER_CHILDREN', '2')
    monkeypatch.setenv('FAKE_SECONDS', '0.4')
    rust_permuter._reset_slots()
    results = []
    threads = [threading.Thread(target=lambda: results.append(run(net, minutes=1))) for _ in range(5)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(60)
    assert len(results) == 5
    peaks = [int(line) for line in (child / 'peak.log').read_text().split()]
    assert len(peaks) == 5 and max(peaks) == 2


def test_waiting_for_a_slot_can_be_stopped(net, child, monkeypatch):
    monkeypatch.setenv('DECOMP_RUST_PERMUTER_CHILDREN', '1')
    rust_permuter._reset_slots()
    held = rust_permuter.slots()
    held.acquire()
    log = Log()
    threading.Timer(0.5, lambda: setattr(log, 'cancelled', True)).start()
    try:
        with pytest.raises(RuntimeError, match='cancelled'):
            run(net, log)
    finally:
        held.release()
    assert not (child / 'args.json').exists()


@pytest.mark.parametrize('setup,message', [('room', 'room'), ('fork', 'imported'), ('rank', 'ranked'), ('all', 'search-profile')])
def test_what_the_child_does_not_search_stays_in_python(net, child, monkeypatch, setup, message):
    options = {}
    if setup == 'room':
        net.links['game'] = object()
        monkeypatch.setenv('DECOMP_RUST_ROOMS', 'off')  # rooms are searched by the Rust child unless this switch is off
    elif setup == 'fork':
        monkeypatch.setattr(net, 'fork_slug', lambda slug: True)
    elif setup == 'rank':
        options['rank_candidates'] = True
    else:
        options['all_repairs'] = True
    with pytest.raises(rust_permuter.Unavailable, match=message):
        run(net, **options)
    assert not (child / 'args.json').exists()


def test_an_all_repairs_pass_runs_in_the_child_with_the_librarys_profile(net, child, monkeypatch, tmp_path):
    from decompnet.app import native_library
    library = tmp_path / 'libdecomprepair_core.dylib'
    library.write_bytes(b'lib')
    monkeypatch.setattr(native_library, 'engine_library', lambda *a: library)
    monkeypatch.setenv('FAKE_ALL_REPAIRS', '1')
    result = run(net, Log(), minutes=deep_permuter.ALL_REPAIRS_MINUTES, variants=deep_permuter.ALL_REPAIRS_VARIANTS, all_repairs=True)
    assert result['engine'] == 'rust'
    arguments = json.loads((child / 'args.json').read_text())
    assert arguments[arguments.index('--search-profile') + 1] == 'all_repairs'
    assert arguments[arguments.index('--engine-lib') + 1] == str(library) and '--engine-config' in arguments
    assert arguments[arguments.index('--max-variants') + 1] == str(deep_permuter.ALL_REPAIRS_VARIANTS)
    run(net, Log())  # an ordinary pass keeps the library's default profile
    assert '--search-profile' not in json.loads((child / 'args.json').read_text())


def test_an_all_repairs_pass_without_the_library_engine_stays_in_python(net, child, monkeypatch):
    """The child's stand-in engine only swaps statements: it is no all-repairs pass, so without the built library Python runs it."""
    from decompnet.app import native_library
    monkeypatch.setattr(native_library, 'engine_library', lambda *a: None)
    monkeypatch.setenv('FAKE_ALL_REPAIRS', '1')
    calls = []
    monkeypatch.setattr(deep_permuter, '_run', lambda *args, **kwargs: calls.append(kwargs) or {'matched': False, 'tested': 0})
    deep_permuter._rust_or_python(net, 'game', 'f0', 10, 100, Log(), 1, {'all_repairs': True})
    assert calls == [{'all_repairs': True}] and not (child / 'args.json').exists()


def test_off_and_a_missing_or_old_gateway_mean_python(net, child, monkeypatch):
    monkeypatch.setenv('DECOMP_RUST_PERMUTER', 'off')
    assert rust_permuter.program() is None
    monkeypatch.setenv('DECOMP_RUST_PERMUTER', '')
    assert rust_permuter.program() is not None  # automatic: the gateway answers `deep-permute --help`
    monkeypatch.setenv('FAKE_NO_HELP', '1')
    rust_permuter._PROBED.clear()
    assert rust_permuter.program() is None  # an older gateway
    monkeypatch.setenv('DECOMP_MCP_GATEWAY', '0')
    assert rust_permuter.program() is None
    with pytest.raises(rust_permuter.Unavailable):
        run(net)


def test_the_python_search_gets_what_is_left_of_the_budget_after_a_crash(net, child, monkeypatch):
    monkeypatch.setenv('FAKE_MODE', 'crash')
    calls, log = [], Log()
    monkeypatch.setattr(deep_permuter, '_run', lambda *args, **kwargs: calls.append((args[3], args[4], kwargs)) or {'matched': False, 'tested': 1})
    result = deep_permuter._rust_or_python(net, 'game', 'f0', 10, 100, log, 1, {'rank_candidates': False})
    assert result == {'matched': False, 'tested': 1}
    minutes, variants, _ = calls[0]
    assert 9.9 < minutes <= 10 and variants == 93
    assert any('searching in Python' in line and 'out of memory' in line for line in log.lines)


def test_without_a_gateway_the_python_search_runs_unchanged_and_says_so(net, monkeypatch):
    monkeypatch.setenv('DECOMP_MCP_GATEWAY', '0')
    calls, log = [], Log()
    monkeypatch.setattr(deep_permuter, '_run', lambda *args, **kwargs: calls.append((args[3], args[4], kwargs)) or {'matched': False, 'tested': 0})
    deep_permuter._rust_or_python(net, 'game', 'f0', 10, 100, log, 3, {'all_repairs': True})
    assert calls == [(10, 100, {'all_repairs': True})]
    assert len(log.lines) == 1 and log.lines[0].startswith('Search engine: Python (')  # the one line that says which engine searched


def test_stop_during_a_rust_search_is_not_a_fallback(net, child, monkeypatch):
    monkeypatch.setenv('FAKE_MODE', 'stoppable')
    monkeypatch.setattr(deep_permuter, '_run', lambda *a, **k: pytest.fail('a Stop must not start the Python search'))
    log = Log()
    log.cancel_on_progress = True
    with pytest.raises(RuntimeError, match='cancelled'):
        deep_permuter._rust_or_python(net, 'game', 'f0', 1, 10, log, 1, {})


def test_the_setting_modes(monkeypatch):
    for value, expected in (('', 'auto'), ('auto', 'auto'), ('off', 'off'), ('0', 'off'), ('No', 'off'), ('on', 'on'), ('force', 'on')):
        monkeypatch.setenv('DECOMP_RUST_PERMUTER', value)
        assert rust_permuter.mode() == expected


def test_a_gateway_with_the_native_judge_gets_a_plan_and_the_stage_folder_is_removed(net, child, monkeypatch, tmp_path):
    from decompnet.app import deep_judge_plan
    stage = tmp_path / 'stage'
    stage.mkdir()
    (stage / 'plan.json').write_text('{}')
    monkeypatch.setenv('FAKE_NATIVE', '1')
    monkeypatch.setattr(rust_permuter, '_PROBED', {})
    monkeypatch.setattr(deep_judge_plan, 'prepare', lambda *a: (str(stage / 'plan.json'), stage))
    run(net, Log())
    arguments = json.loads((child / 'args.json').read_text())
    assert arguments[arguments.index('--judge') + 1] == 'rust' and arguments[arguments.index('--judge-plan') + 1] == str(stage / 'plan.json')
    assert '--judge-argv' in arguments, 'the app judge stays behind it, for whatever could be kept'
    assert not stage.exists()


def test_the_app_judge_alone_when_the_gateway_lacks_the_native_one_or_the_plan_says_no(net, child, monkeypatch):
    from decompnet.app import deep_judge_plan
    monkeypatch.setattr(deep_judge_plan, 'prepare', lambda *a: pytest.fail('a gateway without --judge-plan is not asked for a plan'))
    run(net, Log())
    assert '--judge' not in json.loads((child / 'args.json').read_text())
    monkeypatch.setenv('FAKE_NATIVE', '1')
    monkeypatch.setattr(rust_permuter, '_PROBED', {})
    monkeypatch.setattr(deep_judge_plan, 'prepare', lambda *a: None)  # the plan declines this function
    run(net, Log())
    assert '--judge' not in json.loads((child / 'args.json').read_text())
    monkeypatch.setattr(deep_judge_plan, 'prepare', lambda *a: pytest.fail('switched off'))
    monkeypatch.setenv('DECOMP_RUST_JUDGE', 'off')
    run(net, Log())


def test_a_childs_compile_workers_are_its_share_of_what_the_app_lets_compile(monkeypatch):
    from decompnet.app import deep_throughput
    monkeypatch.delenv('DECOMP_RUST_PERMUTER_WORKERS', raising=False)
    monkeypatch.setattr(deep_throughput, 'width', lambda maximum, slots: 16)
    assert rust_permuter.workers() == 16, 'a lone search gets the whole width'
    assert rust_permuter.workers(running=4) == 4, 'four running share sixteen compiles'
    assert rust_permuter.workers(running=64) == 1, 'never less than one'
    monkeypatch.setenv('DECOMP_RUST_PERMUTER_WORKERS', '3')
    assert rust_permuter.workers(running=4) == 3


def test_children_that_run_together_count_each_other_and_leave_when_they_end(monkeypatch):
    rust_permuter._reset_slots()
    assert [rust_permuter._enter(), rust_permuter._enter(), rust_permuter._enter()] == [1, 2, 3]
    rust_permuter._leave()
    rust_permuter._leave()
    assert rust_permuter._enter() == 2
    rust_permuter._reset_slots()


def test_the_child_is_told_how_many_workers_it_has(net, child, monkeypatch):
    monkeypatch.setenv('DECOMP_RUST_PERMUTER_WORKERS', '2')
    run(net)
    arguments = json.loads((child / 'args.json').read_text())
    assert arguments[arguments.index('--workers') + 1] == '2'


def test_the_engine_context_reads_the_project_as_stored_without_syncing_saved_progress(net, monkeypatch):
    # Syncing first verified other functions' saved C under the search's claim and failed ("you hold another claim"), so the
    # engine ran without arch, header or asm.
    calls = []
    real = net.project_row
    monkeypatch.setattr(net, 'project_row', lambda slug, sync=True: calls.append(sync) or real(slug, sync=False))
    context = rust_permuter.engine_context(net, 'game', net._function('f0', 'game'))
    assert calls == [False] and context['arch']


def test_a_search_on_several_threads_tries_the_rust_search_first(net, monkeypatch):
    # Maximum throughput searches each function on several threads, which always took the Python lanes: no pass used Rust.
    from decompnet.app import deep_parallel
    seen, log = [], Log()
    monkeypatch.setattr(rust_permuter, 'run', lambda *args, **kwargs: seen.append(kwargs) or {'matched': True, 'tested': 3, 'engine': 'rust'})
    monkeypatch.setattr(deep_parallel, 'run', lambda *args, **kwargs: pytest.fail('the Python lanes ran'))
    result = deep_permuter._rust_or_parallel(net, 'game', 'f0', 10, 100, log, 1, 8, {}, True)
    assert result['engine'] == 'rust' and seen == [{'maximum': True, 'base': (10, 100)}]


def test_a_search_on_several_threads_falls_back_to_the_python_lanes(net, monkeypatch):
    from decompnet.app import deep_parallel
    calls, log = [], Log()

    def unavailable(*args, **kwargs):
        raise rust_permuter.Unavailable('ranked and repairs-only passes are searched in Python', quiet=True)

    monkeypatch.setattr(rust_permuter, 'run', unavailable)
    monkeypatch.setattr(deep_parallel, 'run', lambda *args, **kwargs: calls.append((args[3], args[4], args[7], kwargs)) or {'matched': False, 'tested': 0})
    deep_permuter._rust_or_parallel(net, 'game', 'f0', 10, 100, log, 1, 8, {'all_repairs': True}, False)
    assert calls == [(10, 100, 8, {'all_repairs': True})]
    assert len(log.lines) == 1 and log.lines[0].startswith('Search engine: Python (')  # the one line that says which engine searched


def native_plan(monkeypatch, tmp_path):
    from decompnet.app import deep_judge_plan
    stage = tmp_path / 'stage'
    stage.mkdir()
    (stage / 'plan.json').write_text('{}')
    monkeypatch.setenv('FAKE_NATIVE', '1')
    monkeypatch.setattr(rust_permuter, '_PROBED', {})
    monkeypatch.setattr(deep_judge_plan, 'prepare', lambda *a: (str(stage / 'plan.json'), stage))


def test_a_gateway_that_writes_the_records_is_given_their_scope_and_the_judge_keeps_no_stale_history(net, child, monkeypatch, tmp_path):
    """The child files a trial's rows under the scope Python computes (the target and the compiler's identity), and the app's judge
    process, which still judges what could be kept, forgets its held output history around each request so the two never clobber."""
    from decompnet.app import experiment_evidence
    native_plan(monkeypatch, tmp_path)
    monkeypatch.setenv('FAKE_RECORDS', '1')
    run(net, Log())
    arguments = json.loads((child / 'args.json').read_text())
    fn = net._function('f0', 'game')
    assert arguments[arguments.index('--records-scope') + 1] == experiment_evidence.build_scope(net, net.project_row('game'), fn)
    assert '--shared-history' in json.loads(arguments[arguments.index('--judge-argv') + 1])


def test_the_native_search_shares_the_python_searchs_judged_misses(net, child, monkeypatch, tmp_path):
    """The child reads and writes `reuse_trials` under the Python search's own scope, so the first look's misses are not
    compiled again by the full search; a gateway that cannot is given no scope."""
    from decompnet.app import agent_tokens
    native_plan(monkeypatch, tmp_path)
    run(net, Log())
    assert '--trial-scope' not in json.loads((child / 'args.json').read_text())
    monkeypatch.setenv('FAKE_TRIALS', '1')
    monkeypatch.setattr(rust_permuter, '_PROBED', {})
    run(net, Log())
    arguments = json.loads((child / 'args.json').read_text())
    fn = net._function('f0', 'game')
    assert arguments[arguments.index('--trial-scope') + 1] == agent_tokens.target_scope(net, fn, '')


def test_the_app_writes_the_records_when_the_gateway_cannot_or_it_is_switched_off(net, child, monkeypatch, tmp_path):
    native_plan(monkeypatch, tmp_path)
    run(net, Log())  # a gateway whose help does not list --records-scope
    arguments = json.loads((child / 'args.json').read_text())
    assert '--records-scope' not in arguments and '--shared-history' not in json.loads(arguments[arguments.index('--judge-argv') + 1])
    monkeypatch.setenv('FAKE_RECORDS', '1')
    monkeypatch.setattr(rust_permuter, '_PROBED', {})
    monkeypatch.setenv('DECOMP_DEEP_NATIVE_RECORDS', 'off')
    run(net, Log())
    assert '--records-scope' not in json.loads((child / 'args.json').read_text())




def test_the_first_moves_run_once_before_the_child_and_a_match_there_never_reaches_it(net, child, monkeypatch):
    """The Python search's one-shot first moves (other compilers, the saved baseline, machine drafts, mined rules) come before the
    child, which has none of them: what they match ends the turn, and what they spent comes off the child's budget."""
    monkeypatch.delenv('DECOMP_RUST_PREPASS')
    calls = []

    def first_moves(net_, slug, name, minutes, variants, log, profiles, **options):
        calls.append(options)
        assert options['prepass_only'] is True
        return outcomes.pop(0)

    monkeypatch.setattr(deep_permuter, '_run', first_moves)
    outcomes = [{'function': 'f0', 'matched': True, 'tested': 4, 'reason': 'Matched'}]
    result = deep_permuter._rust_or_python(net, 'game', 'f0', 2, 100, Log(), 1, {})
    assert result['matched'] and result['tested'] == 4 and not (child / 'args.json').exists()  # the child never started
    outcomes[:] = [{'prepass': True, 'tested': 7, 'seconds': 30.0, 'best_score': 40}]
    result = deep_permuter._rust_or_python(net, 'game', 'f0', 2, 100, Log(), 1, {})
    arguments = json.loads((child / 'args.json').read_text())
    assert result['engine'] == 'rust' and arguments[arguments.index('--max-variants') + 1] == '93'
    assert float(arguments[arguments.index('--minutes') + 1]) == 1.5  # 2 minutes less the 30 s the first moves took
    assert len(calls) == 2


def test_no_first_moves_when_the_child_will_not_search_or_they_are_switched_off(net, child, monkeypatch):
    monkeypatch.setattr(deep_permuter, '_run', lambda *a, **k: pytest.fail('the first moves ran'))
    assert deep_permuter._rust_or_python(net, 'game', 'f0', 1, 50, Log(), 1, {})['engine'] == 'rust'
    monkeypatch.delenv('DECOMP_RUST_PREPASS')
    monkeypatch.setattr(rust_permuter, 'wants', lambda *a, **k: False)  # a room, a ranked order: the Python search does everything
    ran = []
    monkeypatch.setattr(deep_permuter, '_run', lambda *a, **k: ran.append(k) or {'matched': False, 'tested': 0})
    rust_permuter_run = rust_permuter.run
    monkeypatch.setattr(rust_permuter, 'run', lambda *a, **k: (_ for _ in ()).throw(rust_permuter.Unavailable('no', quiet=True)))
    deep_permuter._rust_or_python(net, 'game', 'f0', 1, 50, Log(), 1, {})
    assert ran == [{}] and rust_permuter_run  # one whole search, not a prepass




def test_the_log_says_which_engine_and_judge_searched(net, child):
    log = Log()
    run(net, log)
    assert any(line.startswith("Search engine: Rust (decomp-repair's search engine; ") and '4 workers' in line for line in log.lines)
    assert not any(line.startswith('Warning') for line in log.lines)


def test_the_stand_in_engine_is_a_warning_in_the_log_and_once_in_the_application_log(net, child, monkeypatch, caplog):
    monkeypatch.setenv('FAKE_ENGINE', 'swap-stub')
    monkeypatch.setenv('FAKE_ENGINE_FALLBACK', 'no engine library was given')
    rust_permuter._WARNED.clear()
    first, second = Log(), Log()
    with caplog.at_level('WARNING'):
        run(net, first)
        run(net, second)
    for log in (first, second):  # every run's own log carries it: that is where the user reads about this search
        assert any('stand-in engine' in line for line in log.lines if line.startswith('Warning'))
        assert any(line.startswith('Search engine: Rust (its stand-in engine') for line in log.lines)
    assert any('no engine library was given' in line for line in first.lines)
    assert len([record for record in caplog.records if 'stand-in engine' in record.getMessage()]) == 1


def test_the_search_log_says_why_a_function_is_searched_in_python(net, child, monkeypatch):
    monkeypatch.setenv('DECOMP_RUST_PERMUTER', 'off')
    assert rust_permuter.why_python(net, 'game') == 'DECOMP_RUST_PERMUTER=off'
    monkeypatch.setenv('DECOMP_RUST_PERMUTER', 'on')
    assert rust_permuter.why_python(net, 'game') == ''
    assert 'ranked' in rust_permuter.why_python(net, 'game', rank_candidates=True)  # this gateway does not rank
    monkeypatch.setenv('FAKE_RANK', '1')
    rust_permuter._PROBED.clear()
    assert rust_permuter.why_python(net, 'game', rank_candidates=True) == ''
    monkeypatch.setattr(net, 'fork_slug', lambda slug: True)
    assert 'imported' in rust_permuter.why_python(net, 'game')


def test_a_python_search_announces_itself_in_the_log(net, monkeypatch):
    monkeypatch.setenv('DECOMP_RUST_PERMUTER', 'off')
    log = Log()
    monkeypatch.setattr(deep_permuter, '_run', lambda *a, **k: {'tested': 0, 'matched': False})
    deep_permuter._rust_or_python(net, 'game', 'f0', 1, 10, log, 1, {})
    assert log.lines[0] == 'Search engine: Python (DECOMP_RUST_PERMUTER=off).'


def test_rust_progress_gives_the_card_its_scores_percentages_and_rates():
    # Without them every Rust search's card read "— → —" and the pass said 0 compiles/s while the children compiled.
    seen = []

    class Reporter:
        def progress(self, value):
            seen.append(value)

    event = {'tried': 300, 'compiled': 240, 'best': 500, 'elapsed': 60, 'family': 'local_weight_ladder'}
    rust_permuter._progress(Reporter(), event, 10, 750, 810, 62, 1)
    value = seen[0]
    assert (value['starting_score'], value['best_score'], value['improvements']) == (810, 500, 1)
    assert value['starting_percent'] == 86.9 and value['best_percent'] == 91.9
    assert value['candidates_per_second'] == 5 and value['compiles_per_second'] == 4
    rust_permuter._progress(Reporter(), {'tried': 0, 'best': None}, 10, 750, 810, 62)
    assert seen[1]['best_score'] == 810 and seen[1]['compiles_per_second'] == 0


def test_a_silent_child_shows_as_waiting_and_a_hung_one_says_what_it_last_printed(net, child, monkeypatch, caplog):
    # Three searches that hung for three minutes left their cards on the Python checks' last phase, and the stop logged nothing.
    monkeypatch.setenv('FAKE_MODE', 'hang')
    monkeypatch.setattr(rust_permuter, 'GRACE_SECONDS', 0.6)
    monkeypatch.setattr(rust_permuter, 'QUIET_SECONDS', 0.2)
    monkeypatch.setattr(rust_permuter, 'PROGRESS_LINE_SECONDS', 0.1)
    monkeypatch.setattr(rust_permuter, 'STOP_SECONDS', 0.5)
    log = Log()
    with caplog.at_level('WARNING'), pytest.raises(NetworkError, match='past its'):
        run(net, log, minutes=0.005)
    phases = [update.get('phase') for update in log.updates]
    assert 'rust search · waiting' in phases and phases[-1] == 'rust search stopped'
    assert any(line.startswith('Rust search: no report for') for line in log.lines)
    assert any('Rust search stopped after' in line and 'Its last output' in line for line in log.lines)
    assert any('hung' in record.getMessage() for record in caplog.records)


def _fake_scoring_gateway(tmp_path, flag=True):
    """A gateway whose `deep-judge-score` answers a miss of 5 for 'miss' sources and exact for the rest."""
    import sys
    script = tmp_path / 'gateway'
    script.write_text(f'''#!{sys.executable}
import json, sys
if sys.argv[1:] == ['deep-judge-score', '--help']:
    print('usage' + (' --plan-per-line' if {flag!r} else ''))
    sys.exit(0)
for line in sys.stdin:
    request = json.loads(line)
    miss = 'miss' in request['source']
    print(json.dumps({{'result': 'scored', 'score': 5 if miss else 0, 'exact': not miss, 'plan': request['plan']}}), flush=True)
''')
    script.chmod(0o755)
    return script


def test_the_pre_search_profile_checks_are_scored_natively_when_the_gateway_can(monkeypatch, tmp_path):
    from decompnet.app import compiler_flags, deep_judge_plan, native_profile_judge
    exe = _fake_scoring_gateway(tmp_path)
    monkeypatch.setattr(rust_permuter, 'program', lambda: exe)
    native_profile_judge._PROBED.clear()
    stages = []

    def prepare(net, slug, name, profile=None):
        stage = tmp_path / f"stage-{profile['toolchain']}"
        stage.mkdir()
        stages.append(stage)
        return str(stage / 'plan.json'), stage
    monkeypatch.setattr(deep_judge_plan, 'prepare', prepare)
    monkeypatch.setattr(compiler_flags, 'known', lambda *args: '')
    net = types.SimpleNamespace()
    fn = {'name': 'f', 'meta': None, 'vram': None}
    lines = []
    with native_profile_judge.session(net, 'game', 'f', lines.append) as scorer:
        assert scorer is not None
        profile = {'toolchain': 'gcc', 'flags': ['-O2']}
        assert native_profile_judge.score(net, fn, profile, 'int miss;') == 5
        assert native_profile_judge.score(net, fn, profile, 'int exact;') is None  # exact: the app's judge decides
        assert native_profile_judge.score(net, {**fn, 'name': 'g'}, profile, 'int miss;') is None  # another function's
        assert native_profile_judge.score(net, fn, {'toolchain': 'ido', 'flags': []}, 'int miss;') == 5
    assert len(stages) == 2 and not any(stage.exists() for stage in stages)  # one plan per profile, removed at the end
    assert lines == ['Pre-search profile checks: 2 compile(s) scored by the native judge.']
    assert native_profile_judge.score(net, fn, profile, 'int miss;') is None  # no session: the app's judge


@pytest.mark.parametrize('why', ['old gateway', 'off', 'no gateway'])
def test_without_the_native_profile_judge_the_checks_stay_with_the_apps_judge(monkeypatch, tmp_path, why):
    from decompnet.app import native_profile_judge
    exe = _fake_scoring_gateway(tmp_path, flag=why != 'old gateway')
    monkeypatch.setattr(rust_permuter, 'program', lambda: None if why == 'no gateway' else exe)
    if why == 'off':
        monkeypatch.setenv('DECOMP_RUST_PROFILE_JUDGE', 'off')
    native_profile_judge._PROBED.clear()
    with native_profile_judge.session(types.SimpleNamespace(), 'game', 'f') as scorer:
        assert scorer is None


def test_the_rust_prepass_runs_inside_a_native_profile_session(net, monkeypatch):
    from decompnet.app import native_profile_judge
    seen = []

    @contextlib.contextmanager
    def session(net_, slug, name, function_log=None):
        seen.append('open')
        yield None
        seen.append('closed')
    monkeypatch.setattr(native_profile_judge, 'session', session)
    monkeypatch.setattr(rust_permuter, 'wants', lambda *args, **kwargs: True)
    monkeypatch.setattr(rust_permuter, 'why_python', lambda *args, **kwargs: '')

    def prepass(*args, **kwargs):
        seen.append(('prepass', kwargs.get('prepass_only')))
        return {'matched': True, 'tested': 1}
    monkeypatch.setattr(deep_permuter, '_run', prepass)
    deep_permuter._rust_or_python(net, 'game', 'f', 1, 10, lambda *a: None, 1, {})
    assert seen == ['open', ('prepass', True), 'closed']


def test_without_the_library_a_real_pass_searches_in_python_and_says_why_once(net, child, monkeypatch, caplog):
    from decompnet.app import native_library
    monkeypatch.delenv('DECOMP_RUST_STAND_IN')
    monkeypatch.setattr(native_library, 'engine_library', lambda *a: None)
    monkeypatch.setattr(rust_permuter, 'missing_library_reason', lambda lib: 'built abc, pinned def')
    rust_permuter._LIBRARY_NOTED.clear()
    with caplog.at_level('WARNING'):
        for _ in range(2):
            with pytest.raises(rust_permuter.Unavailable) as raised:
                run(net, Log())
            assert raised.value.quiet
    assert not (child / 'args.json').exists()  # the stand-in never started
    assert len([r for r in caplog.records if 'built abc, pinned def' in r.getMessage()]) == 1


def test_the_missing_library_reason_names_both_refs(tmp_path, monkeypatch):
    from decompnet.app import native_library
    (tmp_path / 'bin').mkdir()
    (tmp_path / 'bin' / native_library._rust_lib_name()).write_text('x')
    (tmp_path / 'bin' / native_library.REPAIR_LIBRARY_MARK).write_text('old1')
    monkeypatch.setattr(native_library, 'package_folder', lambda: tmp_path)
    monkeypatch.setattr(native_library, 'repair_library_pin', lambda: {'ref': 'new2'})
    monkeypatch.setattr(native_library.repair_library, 'state', '')
    assert rust_permuter.missing_library_reason(native_library) == (
        'the built library is for another decomp-repair ref (built old1, pinned new2)')
    monkeypatch.setattr(native_library.repair_library, 'state', 'building')
    assert 'being built' in rust_permuter.missing_library_reason(native_library)


def test_the_native_judge_decline_names_the_real_cause():
    from types import SimpleNamespace as N

    from decompnet.app.deep_judge_plan import _unnative_invocation
    base = dict(wsl=False, linux_vm=False, cplusplus=False, source_extension='c')
    assert _unnative_invocation('none', N(**base)) == ''
    assert _unnative_invocation('bwrap', N(**base)) == 'the compiler runs in a bwrap sandbox'
    assert 'WSL' in _unnative_invocation('none', N(**{**base, 'wsl': True}))
    assert 'Linux VM' in _unnative_invocation('none', N(**{**base, 'linux_vm': True}))
    # a C++ retry is not a decline any more: the plan says `cplusplus_retry` and the gateway retries a failed C compile as C++ itself
    assert _unnative_invocation('none', N(**{**base, 'cplusplus': True})) == ''


def test_the_learnt_rewrites_are_the_rust_searchs_first_phase_and_the_python_prepass_leaves_them_out(net, child, monkeypatch):
    """Search.mined_rule_pass's candidates (mined_rules.variants of the saved C) go to the child as `--seed-candidates`, made by the
    same call from the same C, and the prepass skips that pass while the child will try them (gateway: SeededEngine's tests)."""
    from decompnet.app import mined_rules
    monkeypatch.setenv('FAKE_SEEDS', '1')
    monkeypatch.delenv('DECOMP_RUST_PREPASS')
    made = [('learnt:1', 'int f0(void) { return 0; }'), ('learnt:2', 'int f0(void) { return 2; }')]
    asked = []
    monkeypatch.setattr(mined_rules, 'variants', lambda net_, arch, source, name: asked.append((arch, source, name)) or made)
    seen = []

    def first_moves(*args, **options):
        seen.append(deep_permuter._LEARNT_IN_RUST.get())
        # the prepass's own pass returns at once, with nothing tried
        assert deep_permuter.Search.mined_rule_pass(None, None, None, None, 50, False) == 50
        return {'prepass': True, 'tested': 0, 'seconds': 0.0, 'best_score': 50}

    monkeypatch.setattr(deep_permuter, '_run', first_moves)
    log = Log()
    result = deep_permuter._rust_or_python(net, 'game', 'f0', 1, 50, log, 1, {})
    assert result['engine'] == 'rust' and seen == [True] and not deep_permuter._LEARNT_IN_RUST.get()
    assert json.loads((child / 'seeds.json').read_text()) == [{'family': f, 'source': c} for f, c in made]
    assert asked == [('mips', 'int f0(void) { return 1; }', 'f0')]
    arguments = json.loads((child / 'args.json').read_text())
    assert not os.path.exists(arguments[arguments.index('--seed-candidates') + 1])  # removed after the search
    assert any('learnt from earlier matches: 2' in line for line in log.lines)


@pytest.mark.parametrize('why', ['old gateway', 'off', 'all repairs'])
def test_the_learnt_rewrites_stay_in_the_python_prepass_when_the_child_cannot_take_them(net, child, monkeypatch, why):
    monkeypatch.delenv('DECOMP_RUST_PREPASS')
    if why != 'old gateway':
        monkeypatch.setenv('FAKE_SEEDS', '1')
    if why == 'off':
        monkeypatch.setenv('DECOMP_RUST_LEARNT', 'off')
    seen = []
    monkeypatch.setattr(deep_permuter, '_run', lambda *a, **k: seen.append(deep_permuter._LEARNT_IN_RUST.get())
                        or {'prepass': True, 'tested': 0, 'seconds': 0.0, 'best_score': 50})
    order = {'all_repairs': True} if why == 'all repairs' else {}
    if why == 'all repairs':
        monkeypatch.setattr(rust_permuter, 'run', lambda *a, **k: {'engine': 'rust', 'learnt': k.get('learnt')})
    result = deep_permuter._rust_or_python(net, 'game', 'f0', 1, 50, Log(), 1, order)
    assert seen == [False] and not (child / 'seeds.json').exists() and result.get('learnt') in (None, False)


def _relocated_child(net, monkeypatch, tmp_path, eligible=True):
    from decompnet.app import native_library
    monkeypatch.setenv('FAKE_SEEDS', '1')
    monkeypatch.setenv('FAKE_EXPAND', '1')
    monkeypatch.setenv('FAKE_NATIVE', '1')
    monkeypatch.delenv('DECOMP_RUST_PREPASS')
    library = tmp_path / 'libdecomprepair_core.dylib'
    library.write_bytes(b'')
    monkeypatch.setattr(native_library, 'engine_library', lambda package=None: library)
    plan = tmp_path / 'plan'
    plan.mkdir()
    monkeypatch.setattr(rust_permuter, '_native_judge', lambda *a: (str(plan / 'plan.json'), str(plan)))
    monkeypatch.setattr(deep_permuter, 'relocated_call_base_eligible', lambda net_, proj, fn: eligible)
    monkeypatch.setattr(net, '_context', lambda project_id, unit: {'header': 'extern char gBase[];'})


def test_the_relocated_call_base_repair_is_the_rust_searchs_first_phase_and_the_python_prepass_leaves_it_out(net, child, monkeypatch,
                                                                                                           tmp_path):
    """Search.repair_relocated_source's direct_relocated_call_base branch: the saved C goes to the child as an expanding seed (its
    repairs made by the library's Rust module from the native judge's rows, gateway: SeededEngine's tests), and the prepass skips it."""
    _relocated_child(net, monkeypatch, tmp_path)
    seen = []

    def first_moves(*args, **options):
        seen.append(deep_permuter._RELOCATED_IN_RUST.get())
        return {'prepass': True, 'tested': 0, 'seconds': 0.0, 'best_score': 50}

    monkeypatch.setattr(deep_permuter, '_run', first_moves)
    log = Log()
    result = deep_permuter._rust_or_python(net, 'game', 'f0', 1, 50, log, 1, {})
    assert result['engine'] == 'rust' and seen == [True] and not deep_permuter._RELOCATED_IN_RUST.get()
    seeds = json.loads((child / 'seeds.json').read_text())
    assert seeds[0] == {'family': 'relocated_source_baseline', 'source': 'int f0(void) { return 1; }',
                        'expand': {'call': 'direct_relocated_call_base.variants',
                                   'args': ['$source', 'f0', 'extern char gBase[];', '$rows']}}
    assert any('relocated source repairs' in line for line in log.lines)


@pytest.mark.parametrize('why', ['ineligible', 'off', 'no native judge'])
def test_the_relocated_call_base_repair_stays_in_python_or_is_left_out_when_the_child_cannot_make_it(net, child, monkeypatch,
                                                                                                     tmp_path, why):
    _relocated_child(net, monkeypatch, tmp_path, eligible=why != 'ineligible')
    if why == 'off':
        monkeypatch.setenv('DECOMP_RUST_RELOCATED', 'off')
    if why == 'no native judge':
        monkeypatch.setattr(rust_permuter, '_native_judge', lambda *a: None)
    seen = []
    monkeypatch.setattr(deep_permuter, '_run', lambda *a, **k: seen.append(deep_permuter._RELOCATED_IN_RUST.get())
                        or {'prepass': True, 'tested': 0, 'seconds': 0.0, 'best_score': 50})
    log = Log()
    deep_permuter._rust_or_python(net, 'game', 'f0', 1, 50, log, 1, {})
    assert seen == [why != 'off']
    assert not (child / 'seeds.json').exists()
    if why == 'no native judge':
        assert any('left out' in line for line in log.lines)


def test_the_python_relocated_pass_skips_only_the_call_base_branch_while_the_rust_search_runs_it(monkeypatch):
    from decompnet.app import deep_permuter as dp
    source = 'void f(void) {\n    char *base = gBase;\n    g((s32)(base + 1));\n}\n'
    search = types.SimpleNamespace(limit=10, tested=0)
    net = types.SimpleNamespace(cfg=lambda proj: (_ for _ in ()).throw(AssertionError('no compile expected')))
    search.net = net
    fn = {'best_source': source, 'vram': 0, 'name': 'f'}
    token = dp._RELOCATED_IN_RUST.set(True)
    try:
        assert dp.Search.repair_relocated_source(search, None, {'arch': 'mips'}, fn, None, 40) == 40
    finally:
        dp._RELOCATED_IN_RUST.reset(token)
    assert dp._relocated_argument(source) and not dp._relocated_argument('void f(void) {}')


def test_a_ranked_pass_searches_in_rust_with_the_targets_constants_as_data(net, child, monkeypatch):
    """The CPU constant ranking runs in the Rust search (gateway/src/deep_rank.rs): the app reads the target's LUI/ORI constants
    as the Python order does and passes them; a target without any passes none (the Python order leaves its batches alone too)."""
    monkeypatch.setenv('FAKE_RANK', '1')
    with net.project_store('game').tx() as db:
        db.execute("UPDATE projects SET big_endian=1 WHERE slug='game'")
        db.execute("UPDATE functions SET target=?, relocs='[]' WHERE name='f0'", (bytes.fromhex('3c02000f3442423f03e0000800821021'),))
    run(net, rank_candidates=True)
    arguments = json.loads((child / 'args.json').read_text())
    assert arguments[arguments.index('--rank-immediates') + 1] == '0xf423f'
    run(net)
    assert '--rank-immediates' not in json.loads((child / 'args.json').read_text())
    with net.project_store('game').tx() as db:
        db.execute("UPDATE functions SET target=? WHERE name='f0'", (bytes.fromhex('03e0000800821021'),))
    run(net, rank_candidates=True)
    assert '--rank-immediates' not in json.loads((child / 'args.json').read_text())


def _diff_gated_child(net, monkeypatch, tmp_path, covers=True):
    _relocated_child(net, monkeypatch, tmp_path, eligible=False)
    monkeypatch.setenv('FAKE_CLIMB', '1')
    monkeypatch.setattr(rust_permuter, 'library_call', lambda name, *args: covers if name == 'diff_gated_repairs.covers' else None)


def test_the_saved_draft_and_draft_restart_passes_are_the_rust_searchs_first_phase_where_the_router_covers_the_compiler(
        net, child, monkeypatch, tmp_path):
    """Search.repair_saved_drafts and Search.draft_restart_pass: their drafts go to the child as expanding seeds (the library's Rust
    router, diff_gated_repairs.proposals, makes the repairs from the native judge's rows; the draft's chain climbs: SeededEngine's
    tests), and the prepass leaves both passes out."""
    _diff_gated_child(net, monkeypatch, tmp_path)
    drafts = [{'family': 'rechecked_saved_attempt', 'source': 'int f0(void) { return 2; }',
               'expand': {'call': 'diff_gated_repairs.proposals', 'limit': 2, 'skip': [], 'args': ['$source']}}]
    monkeypatch.setattr(deep_permuter, 'diff_gated_seeds', lambda net_, proj, fn: drafts)
    seen = []
    monkeypatch.setattr(deep_permuter, '_run', lambda *a, **k: seen.append(deep_permuter._DIFF_GATED_IN_RUST.get())
                        or {'prepass': True, 'tested': 0, 'seconds': 0.0, 'best_score': 50})
    log = Log()
    result = deep_permuter._rust_or_python(net, 'game', 'f0', 1, 50, log, 1, {})
    assert result['engine'] == 'rust' and seen == [True] and not deep_permuter._DIFF_GATED_IN_RUST.get()
    assert json.loads((child / 'seeds.json').read_text()) == drafts
    assert any('saved or machine draft' in line for line in log.lines)


@pytest.mark.parametrize('why', ['off', 'no climb', 'old library', 'no native judge'])
def test_the_draft_passes_stay_in_python_or_are_left_out_when_the_child_cannot_run_them(net, child, monkeypatch, tmp_path, why):
    _diff_gated_child(net, monkeypatch, tmp_path, covers=None if why == 'old library' else True)
    if why == 'off':
        monkeypatch.setenv('DECOMP_RUST_DIFF_GATED', 'off')
    if why == 'no climb':
        monkeypatch.delenv('FAKE_CLIMB')
    if why == 'no native judge':
        monkeypatch.setattr(rust_permuter, '_native_judge', lambda *a: None)
    monkeypatch.setattr(deep_permuter, 'diff_gated_seeds', lambda net_, proj, fn: [{'family': 'x', 'source': 'y'}])
    seen = []
    monkeypatch.setattr(deep_permuter, '_run', lambda *a, **k: seen.append(deep_permuter._DIFF_GATED_IN_RUST.get())
                        or {'prepass': True, 'tested': 0, 'seconds': 0.0, 'best_score': 50})
    log = Log()
    deep_permuter._rust_or_python(net, 'game', 'f0', 1, 50, log, 1, {})
    assert seen == [why == 'no native judge']
    assert not (child / 'seeds.json').exists()
    if why == 'no native judge':
        assert any('left out' in line for line in log.lines)


def _returned(source):
    return source.split('return ')[1][0]


def test_the_draft_seeds_are_the_drafts_the_python_passes_would_screen_with_their_repairs_read_up_front(net, monkeypatch):
    from decompnet import candidate_quality
    from decompnet.app import best_warnings, deep_source_recovery, repair_asm
    monkeypatch.setattr(rust_permuter, 'diff_gated_covers', lambda arch, toolchain: toolchain == 'ido-7.1')
    monkeypatch.setattr(deep_permuter, 'compiler_for', lambda cfg, vram, fn: {'toolchain': 'ido-7.1', 'flags': ['-O2']})
    monkeypatch.setattr(net, '_context', lambda project_id, unit: {'header': 'int g;'})
    monkeypatch.setattr(net, '_judge_with', lambda *a: None, raising=False)
    saved = ['int f0(void) { return 1; }', 'int f0(void) { return 2; }', 'int f0(void) { return 3; }', 'int f0(void) { return 2; }']
    saved += [f'int f0(void) {{ return {n}; }}' for n in range(4, 9)]
    monkeypatch.setattr(deep_source_recovery, 'saved_attempts', lambda store, fid: [{'id': 1}])
    monkeypatch.setattr(deep_source_recovery, 'saved_sources', lambda store, attempts: iter(saved))
    monkeypatch.setattr(candidate_quality, 'records', lambda net_, fn: [{'source_hash': 'ab', 'review': 'pending'},
                                                                        {'source_hash': 'cd', 'review': 'accepted'}])
    monkeypatch.setattr(candidate_quality, 'reported_source', lambda net_, fn, source: source.endswith('return 3; }'))
    monkeypatch.setattr(repair_asm, 'current', lambda net_, proj, asm, source: 'asm of ' + _returned(source))
    monkeypatch.setattr(best_warnings, 'stalled', lambda fn: True)
    with net.project_store('game').tx() as db:
        db.execute("UPDATE functions SET seed='int f0(void) { return 9; }' WHERE name='f0'")
    proj, fn = net.project_row('game'), net._function('f0', 'game')
    seeds = deep_permuter.diff_gated_seeds(net, proj, fn)
    # the saved best, a repeat and a reported draft are not screened; four drafts (each with up to two repairs) fill the twelve trials
    assert [_returned(seed['source']) for seed in seeds] == ['2', '4', '5', '6', '9']
    assert [seed['family'] for seed in seeds] == ['rechecked_saved_attempt'] * 4 + ['machine_draft_restart']
    from decompnet.compiler import MAX_SOURCE_BYTES
    assert seeds[0]['expand'] == {'call': 'diff_gated_repairs.proposals', 'limit': 2, 'skip': ['ab'],
                                  'args': ['$source', 'f0', 'int g;', 'mips', 'ido-7.1', '$rows', 'asm of 2', ['-O2'],
                                           MAX_SOURCE_BYTES, bool(proj['big_endian'])]}
    assert seeds[-1]['expand']['climb'] and seeds[-1]['expand']['limit'] == deep_permuter.DRAFT_RESTART_TRIALS
    assert seeds[-1]['expand']['prefix'] == 'draft_restart:'
    monkeypatch.setattr(deep_permuter, 'compiler_for', lambda cfg, vram, fn: {'toolchain': 'gcc-2.7.2-kmc', 'flags': []})
    assert deep_permuter.diff_gated_seeds(net, proj, fn) == [], 'a compiler the router does not cover yet keeps the Python passes'


@pytest.mark.parametrize('covered', [True, False])
def test_the_python_draft_passes_skip_only_what_the_rust_search_runs(monkeypatch, covered):
    from decompnet.app import deep_permuter as dp
    monkeypatch.setattr(rust_permuter, 'diff_gated_covers', lambda arch, toolchain: covered)
    monkeypatch.setattr(dp, 'compiler_for', lambda cfg, vram, fn: {'toolchain': 'ido-7.1', 'flags': []})
    stores = []
    net = types.SimpleNamespace(cfg=lambda proj: {}, _judge_with=None,
                                project_store=lambda pid: stores.append(pid) or types.SimpleNamespace(),
                                _context=lambda *a: (_ for _ in ()).throw(AssertionError('the draft pass ran')))
    search = types.SimpleNamespace(limit=100, tested=0, net=net, log=lambda *a: None)
    fn = {'id': 1, 'best_source': 'int f(void) { return 1; }', 'vram': 0, 'name': 'f', 'seed': 'x', 'unit': 'u',
          'status': 'open', 'abandons': 99}
    token = dp._DIFF_GATED_IN_RUST.set(True)
    try:
        if covered:
            assert dp.Search.repair_saved_drafts(search, None, {'arch': 'mips', 'id': 1}, fn, None, 40) == 40
            assert dp.Search.draft_restart_pass(search, None, {'arch': 'mips', 'id': 1}, fn, None, 40) == 40
            assert stores == []
        else:
            with pytest.raises(Exception):
                dp.Search.repair_saved_drafts(search, None, {'arch': 'mips', 'id': 1}, fn, None, 40)
            assert stores == [1], 'an uncovered compiler runs the Python pass'
    finally:
        dp._DIFF_GATED_IN_RUST.reset(token)


REJECTED_MANIFEST = ("Fix progress/decompdecomp.json: it must describe this game and reference existing headers (layout entry "
                     "'.L80001000_overlay_007' needs a name, an integer vram and a size above 0).")


def test_a_saved_progress_folder_that_fails_its_sync_never_hides_a_search_result(net, child, monkeypatch):
    """The engine's `net._function` syncs the project's saved folder first (core._project), and after the child saved an improvement that
    sync validates the project's own manifest. A game's own label that the validator rejects made it raise after the search, in every
    one of 36 improving benchmark runs, and replaced the result with an error. The Python search reads inside `looking`; so does this."""
    synced = []

    def failing(slug, *args, **kwargs):
        synced.append(slug)
        raise NetworkError(REJECTED_MANIFEST)

    monkeypatch.setattr(net.progress, 'sync', failing)
    result = run(net, Log())
    assert result['engine'] == 'rust' and result['tested'] == 12 and result['best_score'] == 50
    assert synced == []  # the turn is a look at the database as it stands: nothing syncs the folder


def test_a_result_is_returned_even_when_the_function_cannot_be_read_back(net, child, monkeypatch):
    """A verified improvement is already saved by the child: failing to read it back must not turn into an error."""
    def unreadable(net_, slug, name):
        raise NetworkError(REJECTED_MANIFEST)

    monkeypatch.setattr(rust_permuter, '_stored', unreadable)
    log = Log()
    result = run(net, log)
    assert result['engine'] == 'rust' and result['tested'] == 12 and result['best_score'] == 30  # the child's own best, not the stale 50
    assert any(line.startswith('Warning: the function') and 'could not be read' in line for line in log.lines)


def test_a_project_mode_function_is_searched_by_the_rust_child_only_when_objdiff_is_switched_on(net, child, monkeypatch):
    monkeypatch.setattr(net, 'fork_slug', lambda slug: True)
    monkeypatch.delenv('DECOMP_RUST_OBJDIFF', raising=False)
    assert 'DECOMP_RUST_OBJDIFF=on' in rust_permuter.why_python(net, 'game')
    monkeypatch.setenv('DECOMP_RUST_OBJDIFF', 'on')
    rust_permuter._PROBED.clear()
    assert 'objdiff' in rust_permuter.why_python(net, 'game'), 'an older gateway cannot judge a project'
    monkeypatch.setenv('FAKE_OBJDIFF', '1')
    monkeypatch.setenv('FAKE_NATIVE', '1')
    rust_permuter._PROBED.clear()
    assert rust_permuter.why_python(net, 'game') == ''
    assert 'ranked' in rust_permuter.why_python(net, 'game', rank_candidates=True)
    # the ROM-mode first phases stay in the Python prepass for a project's function
    assert not rust_permuter.learnt_first(net, 'game') and not rust_permuter.relocated_first(net, 'game')


def test_a_project_mode_function_without_its_native_plan_goes_back_to_python_with_the_reason(net, child, monkeypatch):
    from decompnet.app import deep_judge_plan
    monkeypatch.setattr(net, 'fork_slug', lambda slug: True)
    monkeypatch.setenv('DECOMP_RUST_OBJDIFF', 'on')
    monkeypatch.setenv('FAKE_OBJDIFF', '1')
    monkeypatch.setenv('FAKE_NATIVE', '1')
    rust_permuter._PROBED.clear()
    monkeypatch.setattr(deep_judge_plan, 'prepare_explained', lambda *a: (None, 'a project-mode function: the unit has objdiff symbol mappings'))
    with pytest.raises(rust_permuter.Unavailable, match='symbol mappings'):
        run(net, Log())
    assert not (child / 'args.json').exists(), 'the child never started'


def test_a_project_mode_function_is_given_its_objdiff_plan_and_its_draft_and_no_rom_scopes(net, child, monkeypatch, tmp_path):
    from decompnet.app import deep_judge_plan
    monkeypatch.setattr(net, 'fork_slug', lambda slug: True)
    monkeypatch.setenv('DECOMP_RUST_OBJDIFF', 'on')
    monkeypatch.setenv('FAKE_OBJDIFF', '1')
    monkeypatch.setenv('FAKE_NATIVE', '1')
    monkeypatch.setenv('FAKE_RECORDS', '1')
    monkeypatch.setenv('FAKE_TRIALS', '1')
    rust_permuter._PROBED.clear()
    stage = tmp_path / 'objdiff-stage'
    stage.mkdir()
    (stage / 'plan.json').write_text('{}')
    (stage / 'draft.c').write_text('int f0(void) { return 1; }\n')
    monkeypatch.setattr(deep_judge_plan, 'prepare_explained', lambda *a: ((str(stage / 'plan.json'), stage), ''))
    monkeypatch.setattr(rust_permuter, '_engine_arguments', lambda *a, **k: ['--engine-lib', '/x'])
    run(net, Log())
    arguments = json.loads((child / 'args.json').read_text())
    assert arguments[arguments.index('--judge') + 1] == 'rust'
    assert arguments[arguments.index('--judge-plan') + 1] == str(stage / 'plan.json')
    assert arguments[arguments.index('--draft-source') + 1] == str(stage / 'draft.c')
    assert '--records-scope' not in arguments and '--trial-scope' not in arguments, 'those scopes are ROM mode\'s'
    assert not stage.exists(), 'the stage folder is removed when the search ends'


def test_a_project_modes_engine_context_is_its_header_and_arch_only(net, monkeypatch):
    monkeypatch.setattr(net, 'fork_slug', lambda slug: True)
    monkeypatch.setattr(net, 'forks', type('Forks', (), {'permuter_header': staticmethod(lambda slug, name: f'/* header of {name} */')})(), raising=False)
    context = rust_permuter.engine_context(net, 'game', net._function('f0', 'game'))
    assert context == {'arch': 'mips', 'header': '/* header of f0 */'}


def test_an_improvement_earns_the_budget_again_and_the_log_and_the_card_follow_it(net, child, monkeypatch):
    monkeypatch.setenv('FAKE_MODE', 'extend')
    monkeypatch.setenv('FAKE_EXTEND', '1')
    rust_permuter._PROBED.clear()
    log = Log()
    result = run(net, log, minutes=1, variants=100, base=(1, 100))
    arguments = json.loads((child / 'args.json').read_text())
    assert arguments[arguments.index('--extend-minutes') + 1] == '1' and arguments[arguments.index('--extend-variants') + 1] == '100'
    assert any(line.startswith('Budget extended after an improvement (best 20): up to 103 candidates, 60 more seconds (extension 1)')
               for line in log.lines)
    assert result['extensions'] == 1 and result['extra_variants'] == 3
    # the card shows the budget as it grew, not the one the search started with
    limits = [(update.get('variant_limit'), update.get('seconds_left')) for update in log.updates if update.get('phase') == 'rust search']
    assert limits[0][0] == 100 and limits[-1][0] == 103 and limits[-1][1] > 100  # 121 s of budget, 2 s in


def test_the_extension_is_asked_for_only_when_it_can_be_given(net, child, monkeypatch):
    exe = rust_permuter.program()
    base = (2, 100)
    monkeypatch.setenv('FAKE_EXTEND', '1')
    rust_permuter._PROBED.clear()
    assert rust_permuter.extend_arguments(exe, Log(), base) == ['--extend-minutes', '2', '--extend-variants', '100']
    assert rust_permuter.extend_arguments(exe, Log(), None) == []
    capped = Log()
    capped.maximum_seconds = 120  # a caller that caps the run (release repairs, maintenance) owns its budget and gets no more
    assert rust_permuter.extend_arguments(exe, capped, base) == []
    monkeypatch.setenv('DECOMP_RUST_EXTEND', 'off')
    assert rust_permuter.extend_arguments(exe, Log(), base) == []
    monkeypatch.delenv('DECOMP_RUST_EXTEND')
    monkeypatch.delenv('FAKE_EXTEND')  # a gateway that does not list the flag
    rust_permuter._PROBED.clear()
    assert rust_permuter.extend_arguments(exe, Log(), base) == []


def test_the_first_moves_are_part_of_the_budget_not_before_it(net, child, monkeypatch):
    """A search asked for 2 minutes gets what the Python search's own clock has left after its first moves (not a fresh minute at least),
    and an improvement later earns the WHOLE original budget again."""
    monkeypatch.delenv('DECOMP_RUST_PREPASS')
    monkeypatch.setenv('FAKE_EXTEND', '1')
    rust_permuter._PROBED.clear()
    monkeypatch.setattr(deep_permuter, '_run', lambda *a, **k: {'prepass': True, 'tested': 7, 'seconds': 45.0, 'best_score': 40,
                                                                   'seconds_left': 75.0, 'variants_left': 80})
    deep_permuter._rust_or_python(net, 'game', 'f0', 2, 100, Log(), 1, {})
    arguments = json.loads((child / 'args.json').read_text())
    assert float(arguments[arguments.index('--minutes') + 1]) == 1.25 and arguments[arguments.index('--max-variants') + 1] == '80'
    assert arguments[arguments.index('--extend-minutes') + 1] == '2' and arguments[arguments.index('--extend-variants') + 1] == '100'


def test_a_budget_the_first_moves_used_up_is_not_given_a_fresh_minute(net, child, monkeypatch):
    """The old floor ('never less than one minute') gave a 1-minute search a full minute of Rust search after first moves that had taken
    20 s of it: 80 s for a 60 s request. With nothing worth starting a child for left, the search ends as the Python search does."""
    monkeypatch.delenv('DECOMP_RUST_PREPASS')
    ran = []
    monkeypatch.setattr(deep_permuter, '_run', lambda *a, **k: ran.append(k) or {'function': 'f0', 'matched': False, 'tested': 40,
                                                                                    'reason': 'Time or candidate limit reached'})
    result = deep_permuter._rust_or_python(net, 'game', 'f0', 1, 100, Log(), 1, {})
    assert result['tested'] == 40 and not (child / 'args.json').exists() and ran == [{'prepass_only': True}]


def test_what_is_left_after_the_first_moves_must_be_worth_a_child():
    assert deep_permuter.prepass_budget_left(48.0, 300) and deep_permuter.prepass_budget_left(10.0, 1)
    assert not deep_permuter.prepass_budget_left(9.9, 300) and not deep_permuter.prepass_budget_left(-3.0, 300)
    assert not deep_permuter.prepass_budget_left(60.0, 0) and not deep_permuter.prepass_budget_left(60.0, -5)


def test_a_probe_that_timed_out_is_asked_again(monkeypatch):
    """A busy machine at start made `deep-lanes --help` miss its 3 seconds once; the gateway then looked unsupported until the
    app restarted, and a Rust-searched pass started a Python child per lane. A probe that could not run expires; an answer stays."""
    import subprocess
    monkeypatch.setattr(rust_permuter, '_PROBED', {})
    monkeypatch.setattr(rust_permuter, '_PROBE_FAILED', {})
    clock = [100.0]
    monkeypatch.setattr(rust_permuter.time, 'monotonic', lambda: clock[0])
    calls = []

    def run(argv, **kwargs):
        calls.append(argv)
        if len(calls) == 1:
            raise subprocess.TimeoutExpired(argv, 3)
        return subprocess.CompletedProcess(argv, 0, stdout='"turn" "frontier"', stderr='')

    monkeypatch.setattr(rust_permuter.subprocess, 'run', run)
    assert rust_permuter._lanes_supported('gw') is False
    clock[0] += 5
    assert rust_permuter._lanes_supported('gw') is False and len(calls) == 1  # not asked again at once
    clock[0] += rust_permuter.PROBE_RETRY_SECONDS
    assert rust_permuter._lanes_supported('gw') is True and len(calls) == 2
    clock[0] += 1000
    assert rust_permuter._lanes_supported('gw') is True and len(calls) == 2  # an answer is kept


@pytest.mark.parametrize('toolchain', ['ido-5.3', 'gcc-2.7.2-kmc'])
def test_diff_gated_first_skips_python_draft_passes_for_ido53_and_kmc(net, child, monkeypatch, tmp_path, toolchain):
    _diff_gated_child(net, monkeypatch, tmp_path, covers=True)
    assert rust_permuter.diff_gated_first(net, 'game') is True
    assert rust_permuter.diff_gated_covers('mips', toolchain) is True
    monkeypatch.setattr(deep_permuter, 'compiler_for', lambda cfg, vram, fn: {'toolchain': toolchain, 'flags': ['-O2']})
    stores = []
    stub_net = types.SimpleNamespace(cfg=lambda proj: {}, _judge_with=None,
                                     project_store=lambda pid: stores.append(pid) or types.SimpleNamespace(),
                                     _context=lambda *a: (_ for _ in ()).throw(AssertionError('draft pass ran')))
    search = types.SimpleNamespace(limit=100, tested=0, net=stub_net, log=lambda *a: None)
    fn = {'id': 1, 'best_source': 'int f(void) { return 1; }', 'vram': 0, 'name': 'f', 'seed': 'x', 'unit': 'u',
          'status': 'open', 'abandons': 99}
    token = deep_permuter._DIFF_GATED_IN_RUST.set(True)
    try:
        assert deep_permuter.Search.repair_saved_drafts(search, None, {'arch': 'mips', 'id': 1}, fn, None, 40) == 40
        assert deep_permuter.Search.draft_restart_pass(search, None, {'arch': 'mips', 'id': 1}, fn, None, 40) == 40
        assert stores == []
    finally:
        deep_permuter._DIFF_GATED_IN_RUST.reset(token)


def test_prepass_baseline_uses_native_judge_for_misses_and_falls_back_otherwise(monkeypatch):
    from decompnet.app import native_profile_judge

    monkeypatch.setattr(deep_permuter, 'compiler_for', lambda cfg, vram, fn: {'toolchain': 'ido-5.3', 'flags': ['-O2']})
    py_calls = []

    class StubSearch:
        def __init__(self, relinked=None):
            self.tested = 0
            self.net = types.SimpleNamespace(cfg=lambda proj: {})
            self.relinked_baseline = relinked

        def _baseline(self, agent, proj, fn, state, fork):
            py_calls.append(fn['name'])
            return 120, 1

    class StubState:
        def __init__(self):
            self.added = 0

        def add(self, **kw):
            self.added += kw.get('variants', 0)

    proj = {'arch': 'mips', 'slug': 'game'}
    fn = {'name': 'f0', 'vram': 0x80001000, 'best_source': 'int f0(void) { return 1; }', 'best_score': 100}

    # Miss >= best_score: answered natively, skips Python _baseline.
    monkeypatch.setattr(native_profile_judge, 'score', lambda net, fn_, prof, src: 100)
    search, state = StubSearch(), StubState()
    score, native = deep_permuter._prepass_baseline(search, None, proj, fn, state, None)
    assert (score, native) == (100, True) and search.tested == 1 and state.added == 1 and py_calls == []

    # Improvement (< best_score): falls back to Python _baseline so improvement recording runs.
    monkeypatch.setattr(native_profile_judge, 'score', lambda net, fn_, prof, src: 80)
    search, state = StubSearch(), StubState()
    score, native = deep_permuter._prepass_baseline(search, None, proj, fn, state, None)
    assert (score, native) == (120, False) and py_calls == ['f0']

    # Native returns None (exact match, compile failure, or no session): falls back to Python _baseline.
    monkeypatch.setattr(native_profile_judge, 'score', lambda net, fn_, prof, src: None)
    search, state = StubSearch(), StubState()
    score, native = deep_permuter._prepass_baseline(search, None, proj, fn, state, None)
    assert (score, native) == (120, False) and py_calls == ['f0', 'f0']

    # Relinked baseline recovery pending: falls back to Python _baseline.
    monkeypatch.setattr(native_profile_judge, 'score', lambda net, fn_, prof, src: 100)
    search, state = StubSearch(relinked={'baseline': fn['best_source']}), StubState()
    score, native = deep_permuter._prepass_baseline(search, None, proj, fn, state, None)
    assert (score, native) == (120, False) and py_calls == ['f0', 'f0', 'f0']


def test_prepass_only_skips_function_diff_and_candidate_order(net, monkeypatch):
    from decompnet.app import deep_line_order, deep_profile_sweep, native_profile_judge, profile_probe

    monkeypatch.setattr(net, 'cfg', lambda proj: {'compiler': {'toolchain': 'ido-5.3', 'flags': ['-O2']}})

    monkeypatch.setattr(net, 'function_diff',
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError('function_diff ran in prepass_only')))
    monkeypatch.setattr(deep_line_order, 'for_function',
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError('deep_line_order ran in prepass_only')))
    monkeypatch.setattr(deep_permuter.Search, '_compiler_preflight', lambda self, proj, fn, state, deadline: {'tested': 0})
    monkeypatch.setattr(deep_profile_sweep, 'run', lambda *a, **k: False)
    monkeypatch.setattr(profile_probe, 'run', lambda *a, **k: False)
    monkeypatch.setattr(deep_permuter.Search, '_baseline',
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError('Python _baseline ran on native miss')))
    monkeypatch.setattr(native_profile_judge, 'score', lambda net_, fn_, prof, src: fn_['best_score'])
    monkeypatch.setattr(deep_permuter.Search, 'repair_relocated_source', lambda self, a, p, f, s, b: b)
    monkeypatch.setattr(deep_permuter.Search, 'better_saved_baseline', lambda self, a, p, f, s, b: b)
    monkeypatch.setattr(deep_permuter.Search, 'repair_saved_drafts', lambda self, a, p, f, s, b: b)
    monkeypatch.setattr(deep_permuter.Search, 'draft_restart_pass', lambda self, a, p, f, s, b: b)
    monkeypatch.setattr(deep_permuter.Search, 'mined_rule_pass', lambda self, a, p, f, b, fk: b)

    result = deep_permuter._run(net, 'game', 'f0', 2, 100, Log(), 1, prepass_only=True)
    assert result['prepass'] is True and result['tested'] == 1


def test_reprobe_improved_probes_a_saved_c_the_rounds_improved(monkeypatch):
    """An N64 function's rounds went 120 -> 60 under -mfp64 and the 60 C was exact under -mfp32: the pass's one probe
    at its start had judged only the 120 C. The improved C is probed again; an unchanged one is not."""
    from decompnet.app import profile_probe

    class Holder:
        def __init__(self):
            self.held = []

        def _hold(self, agent, fn, count_turn=True):
            self.held.append(fn['name'])
            return True

        def _let_go(self, agent, fn):
            self.held.append('let go')

    seen = []
    monkeypatch.setattr(profile_probe, 'run', lambda search, agent, proj, fn, source: seen.append(source) or True)
    improved = {'name': 'f0', 'status': 'open', 'best_score': 60, 'best_source': 'int f0(void) { return 60; }'}
    search = Holder()
    exact, probed = deep_permuter._reprobe_improved(search, None, {}, improved, 'int f0(void) { return 120; }')
    assert exact is True and seen == [probed] and '60' in probed and search.held == ['f0', 'let go']

    seen.clear()
    assert deep_permuter._reprobe_improved(Holder(), None, {}, improved, probed) == (False, probed) and not seen
    matched = {**improved, 'status': 'matched', 'best_score': 0}
    assert deep_permuter._reprobe_improved(Holder(), None, {}, matched, 'x') == (False, 'x') and not seen


def test_reprobe_improved_reads_the_functions_database_row(monkeypatch):
    """The pass hands it `net._function(...)`, a sqlite3.Row with no `.get`: it stopped there with AttributeError."""
    import sqlite3

    from decompnet.app import profile_probe

    class Holder:
        def _hold(self, agent, fn, count_turn=True):
            return True

        def _let_go(self, agent, fn):
            pass

    monkeypatch.setattr(profile_probe, 'run', lambda search, agent, proj, fn, source: True)
    db = sqlite3.connect(':memory:')
    db.row_factory = sqlite3.Row
    row = db.execute("SELECT 'f0' AS name, 'open' AS status, 60 AS best_score, "
                     "'int f0(void) { return 60; }' AS best_source").fetchone()
    exact, probed = deep_permuter._reprobe_improved(Holder(), None, {}, row, 'int f0(void) { return 120; }')
    assert exact is True and '60' in probed
