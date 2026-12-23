import os
import re
import tempfile
from pathlib import Path

# Export/build subprocesses change cwd. Keep them on this checkout even when the
# test interpreter is editable to another worktree and PYTHONPATH started relative.
_CHECKOUT = Path(__file__).resolve().parents[1]
_python_paths = [str(_CHECKOUT / "src"), str(_CHECKOUT)]
_python_paths.extend(str(Path(p or ".").resolve()) for p in os.environ.get("PYTHONPATH", "").split(os.pathsep))
os.environ["PYTHONPATH"] = os.pathsep.join(dict.fromkeys(_python_paths))

# Test runs share the computer with the user's app and its helpers, often several at once from different worktrees.
# At normal priority, three runs of 18 workers each took their turns ahead of the app: one-row database reads waited
# seconds, and an agent's calls averaged 40 s. Workers, and the compilers they start, inherit this; it only gives way
# (an idle computer runs them as fast). DECOMP_TEST_NICE sets it (0: off); CI has nobody to give way to.
TEST_NICE = int(os.environ.get("DECOMP_TEST_NICE", "0" if os.environ.get("CI") else "10"))
if TEST_NICE > 0 and hasattr(os, "nice") and os.nice(0) < TEST_NICE:  # (a worker inherits its run's: not added again)
    os.nice(TEST_NICE - os.nice(0))
# Most workers `-n auto` starts, for the same reason: a run took as many as there are cores.
MAX_TEST_WORKERS = 6


def pytest_xdist_auto_num_workers(config):
    """`-n auto` (addopts): at most MAX_TEST_WORKERS on a user's computer. PYTEST_XDIST_AUTO_NUM_WORKERS (xdist's own)
    or `-n 12` asks for more, and CI uses every core."""
    cores = os.cpu_count() or 1
    if named := os.environ.get("PYTEST_XDIST_AUTO_NUM_WORKERS"):
        return int(named)
    return cores if os.environ.get("CI") else min(MAX_TEST_WORKERS, cores)


# the apps the tests start never look for updates on the network (tests/test_updates.py checks that part offline)
os.environ.setdefault("DECOMP_UPDATES", "off")
# Post-match compiler analysis is explicitly exercised with fake workers in its own tests.
os.environ["DECOMP_REPAIR_ANALYSIS"] = "off"
# nothing a test starts may reach the user's own app or projects: listing agents' models runs the agent CLIs
# installed on this computer, and Antigravity's settings once started the user's real app through the old
# `decomp mcp` bridge, with this test environment, while it was restarting into an update
os.environ["DECOMP_HOME"] = tempfile.mkdtemp(prefix="decomp-tests-")
# and the app looks for installed agents in the background as it starts: here it only looks where they are, and
# never runs one (agents.detect)
# the match-function skill's machine-wide matcher slots (slots.py): never the user's own queue and limit
os.environ["DD_MATCHER_SLOTS_DIR"] = tempfile.mkdtemp(prefix="decomp-test-slots-")
os.environ.pop("DD_MATCHER_SLOTS", None)
os.environ["DECOMP_DETECT_AGENTS"] = "off"
os.environ["DECOMP_AUTO_TOOLS"] = "off"  # no test downloads a tool (permute.ensure_available)
os.environ["DECOMP_ERROR_REPORTS_URL"] = ""  # no test sends a crash report
os.environ["DECOMP_RT64_AUTOBUILD"] = "0"  # nor builds the RT64 adapter in the background
# nor runs a game in the installed mupenRE: an N64 import does (consoles/n64/code.py, looking for code loaded at run time),
# and with 16 workers a dozen emulators booted the demo ROM at once and outlived their tests. The tests of the real
# emulator need the user's own ROM (DECOMP_TEST_N64_ROM), and keep it when one is named.
if not os.environ.get("DECOMP_TEST_N64_ROM"):
    os.environ.setdefault("DECOMP_EMULATOR", "0")
os.environ["DECOMP_NATIVE_LIBRARY"] = "0"  # nor compiles the shared test environment's repair library
os.environ["DECOMP_REPAIR_TOKENS"] = tempfile.mkdtemp(prefix="decomp-test-tokens-")  # nor waits for a real compile
os.environ["DECOMP_RULE_UPDATES"] = "0"    # nor downloads newer repair rules
os.environ["DECOMP_PROCESS_NAMES"] = "0"  # nor hard-links renamed interpreters into the test environment (test_process_names)
# nothing a test runs opens a window on the user's screen (app/window.py), a browser tab (webbrowser), or a tray icon
os.environ["DECOMP_WINDOW"] = "0"
# helpers connect to the app itself; tests/test_mcp_gateway.py starts the gateway by hand
os.environ["DECOMP_MCP_GATEWAY"] = "0"
# tests count compiler invocations; one test's stored objects must not answer another's (tests/test_compile_cache.py
# turns the persistent object cache on for itself)
os.environ["DECOMP_OBJECT_CACHE_MB"] = "0"
os.environ["DECOMP_ATTEMPT_WORKERS"] = "0"  # tests can opt into real worker execution
os.environ["DECOMP_AUTOPILOT_PROCESS"] = "0"  # Autopilot runs in the test's process, except tests/test_autopilot_worker.py
os.environ["DECOMP_SUGGESTION_PROCESS"] = "0"  # accepting waiting suggestions runs in the test's process, except tests/test_suggestion_worker.py
os.environ["DECOMP_TOOL_WORKERS"] = "0"  # briefs are built in the test's process, except tests/test_tool_workers.py
os.environ["DECOMP_RENDER_WORKERS"] = "0"  # progress renders in this process, except tests/test_render_worker.py
os.environ["DECOMP_DEEP_LANE_MEMORY_MB"] = "0"  # nor size lanes by this computer's free memory (tests/test_lane_memory.py)
os.environ["DECOMP_DEEP_LANES"] = "0"  # deep passes judge in this process (patched searches), except tests/test_deep_lanes.py
# PS1/PS2 imports would download libretro's title lists (consoles/playstation_titles): tests read an empty folder,
# and tests/test_playstation_titles.py gives itself small lists
os.environ["DECOMPNET_PLAYSTATION_TITLES"] = tempfile.mkdtemp(prefix="decomp-tests-titles-")
os.environ.setdefault("BROWSER", "true")
os.environ.setdefault("DECOMP_TRAY", "0")
os.environ.setdefault("DECOMP_OFFLOAD", "0")  # tests that want the proposal subprocess install it themselves
# nor the wine prefix the user's app runs Visual C++ 2017 in (toolchains/.wine, a development copy's .wine-dev: #146):
# a test that names no prefix of its own (the own_wine_prefix fixture) gets this one, so a wine program it starts,
# or the server it leaves running, is never in the app's prefix (review of #138: three tests used it). One set before
# the tests (a scratch home's) is kept.
WINE_PREFIX = None if os.environ.get("DECOMPNET_WINE_PREFIX") else tempfile.mkdtemp(prefix="decomp-tests-wine-")
if WINE_PREFIX:
    os.environ["DECOMPNET_WINE_PREFIX"] = WINE_PREFIX


def pytest_sessionfinish(session, exitstatus):
    import shutil
    from pathlib import Path

    shutil.rmtree(os.environ["DECOMP_HOME"], ignore_errors=True)
    if WINE_PREFIX:  # (its server first: one a test left running would hold the folder)
        from decompnet import wine

        wine.stop(Path(WINE_PREFIX))
        shutil.rmtree(WINE_PREFIX, ignore_errors=True)


def _shared_build_modules():
    """Test modules that build into the shared, gitignored projects/<demo>/build/ folder.

    Every xdist worker uses the same checkout, and different modules build the same demo
    with different compilers. Detecting them from the source keeps the list honest as
    modules are added; a false positive only costs a little parallelism.
    """
    hint = re.compile(r"\bbuild\.py\b|test_rom import built")
    folder = Path(__file__).parent
    return {p.name for p in folder.glob("test_*.py")
            if hint.search(p.read_text(encoding="utf-8", errors="replace"))}


def pytest_xdist_make_scheduler(config, log):
    """Keep the demo-building modules on one worker; run everything else in parallel.

    Without this, two workers can build the same demo at the same time and read each
    other's output. The shared modules become one loadscope work unit, so they stay
    serial relative to each other while the rest of the suite spreads across workers.
    """
    from xdist.scheduler.loadscope import LoadScopeScheduling

    shared = _shared_build_modules()

    class SharedBuildScheduling(LoadScopeScheduling):
        def _split_scope(self, nodeid):
            module = nodeid.replace("\\", "/").split("::", 1)[0].rsplit("/", 1)[-1]
            if module in shared:
                return "shared-demo-builds"
            return super()._split_scope(nodeid)

    return SharedBuildScheduling(config, log)


import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def _no_progress_wait(monkeypatch):
    """A tool call disturbed by a save waits up to 90 s for it (tools.PROGRESS_RETRY_SECONDS); tests that expect the
    disturbance as an error would wait that long, so they get none. Tests of the wait set their own."""
    from decompnet.app import tools
    monkeypatch.setattr(tools, "PROGRESS_RETRY_SECONDS", 0)


@pytest.fixture(autouse=True)
def _own_disabled_compilers(monkeypatch, tmp_path_factory):
    """Compilers the user switched off in their app (disabled.json beside the installed toolchains, which tests share
    to find compilers) must not change what tests see. A test that points DECOMPNET_TOOLCHAINS elsewhere keeps its own."""
    from decompnet import toolchains
    real, shared = toolchains._disabled_file, toolchains.root()
    none = tmp_path_factory.getbasetemp() / "no-disabled-compilers.json"
    monkeypatch.setattr(toolchains, "_disabled_file", lambda: none if toolchains.root() == shared else real())


# A test that runs away with memory or never returns must not take the machine with it. One test grew a worker to
# 15 GB (14 GB of it compressed, which resident-size checks miss) and kept it for over 15 minutes. Each test process
# watches its own physical footprint and, above the limit, names the test, prints every thread's stack and ends
# itself: the test fails ("worker crashed") and xdist carries on with a new worker. DECOMP_TEST_MEMORY_MB sets the
# limit (0: off). The per-test time limit is pytest-timeout's (addopts).
# The limit is what one test adds to its process (from that test's start): a worker runs thousands of tests and
# grows by what they leave cached, and an absolute limit ended a worker every ~20% of a full run, the test that
# crossed it named though it added nothing; xdist then never handed the dead worker's remaining tests on, and the run
# waited at 97% until its time ran out (2,010 tests never run). A worker past three times the limit still ends.
MEMORY_LIMIT_MB = int(os.environ.get("DECOMP_TEST_MEMORY_MB", "4096"))
_running = {"test": None, "start_mb": None}
_config = {}


def memory_mb() -> float | None:
    """This process's physical footprint in MB: what it holds in memory including what the system compressed or
    swapped out for it (Activity Monitor's "Memory"). None where it can't be read."""
    import sys
    if sys.platform == "darwin":
        import ctypes
        class Usage(ctypes.Structure):  # rusage_info_v2's leading fields (sys/resource.h)
            _fields_ = [("uuid", ctypes.c_uint8 * 16)] + [(name, ctypes.c_uint64) for name in (
                "user_time", "system_time", "pkg_idle_wkups", "interrupt_wkups", "pageins", "wired_size",
                "resident_size", "phys_footprint", "proc_start_abstime", "proc_exit_abstime", "child_user_time",
                "child_system_time", "child_pkg_idle_wkups", "child_interrupt_wkups", "child_pageins",
                "child_elapsed_abstime", "diskio_bytesread", "diskio_byteswritten")]
        try:
            libproc = ctypes.CDLL("/usr/lib/libproc.dylib")
            usage = Usage()
            if libproc.proc_pid_rusage(os.getpid(), 2, ctypes.byref(usage)) != 0:
                return None
            return usage.phys_footprint / 2**20
        except OSError:
            return None
    try:
        fields = dict(line.split(":", 1) for line in Path("/proc/self/status").read_text().splitlines() if ":" in line)
        return sum(int(fields.get(key, "0 kB").split()[0]) for key in ("VmRSS", "VmSwap")) / 1024
    except (OSError, ValueError):
        return None


def _watch_memory(limit_mb, interval=1.0, stop=None):
    import faulthandler
    import sys
    import threading
    import time
    stop = stop or threading.Event()
    while not stop.wait(interval):
        used = memory_mb()
        if used is None:
            continue
        start = _running.get("start_mb")
        added = used - start if start is not None else used
        if added <= limit_mb and used <= 3 * limit_mb:
            continue
        try:  # (pytest captures stderr at the descriptor, and an ended process never hands it back: show it now)
            _config["config"].pluginmanager.getplugin("capturemanager").suspend_global_capture(in_=False)
        except Exception:
            pass
        stream = sys.__stderr__
        stream.write(f"\n{_running['test'] or 'pytest'} added {added:,.0f} MB (the process: {used:,.0f} MB), over the "
                     f"{limit_mb:,} MB a test may add or three times that in all (DECOMP_TEST_MEMORY_MB); ending this test "
                     "process. Where every thread was:\n")
        stream.flush()
        faulthandler.dump_traceback(file=stream, all_threads=True)
        stream.flush()
        time.sleep(0.2)
        os._exit(70)


# Agents ran the whole suite, or every file that mentioned a module's name, to check a one-line change. Instructions alone
# did not stop it, so outside CI a run of more whole test files than this is refused: tools/affected_tests.py picks the
# tests a change affects. Named tests (file::test) don't count. DECOMP_TEST_ALL=1 runs anything, when the user asks.
MAX_TEST_FILES = 20


def refusal(args, cwd, env) -> str:
    """Why a run of `args` (pytest's, from `cwd`) is too broad for a user's computer; empty when it may run."""
    if env.get("CI") or env.get("DECOMP_TEST_ALL") == "1" or env.get("DECOMP_TEST_PICKED") == "1":
        return ""
    files = set()
    for arg in args:
        if "::" in str(arg):
            continue
        path = Path(cwd, str(arg))
        files.update(path.rglob("test_*.py") if path.is_dir() else [path])
    if len(files) <= MAX_TEST_FILES:
        return ""
    return (f"Not running {len(files)} test files: that is for CI. Run the tests your change affects with\n"
            "    uv run python tools/affected_tests.py --run\n"
            f"or name at most {MAX_TEST_FILES} files or single tests (file::test). Only if the user asks for a broad "
            "run: DECOMP_TEST_ALL=1.")


def pytest_configure(config):
    _config["config"] = config
    listing = config.option.collectonly or getattr(config.option, "lf", False)
    if not listing and not hasattr(config, "workerinput"):  # (once, in the run itself, before anything is collected)
        if why := refusal(config.args, config.invocation_params.dir, os.environ):
            raise pytest.UsageError(why)
    if MEMORY_LIMIT_MB > 0 and memory_mb() is not None:
        import threading
        threading.Thread(target=_watch_memory, args=(MEMORY_LIMIT_MB,), name="test-memory-guard", daemon=True).start()


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_protocol(item, nextitem):
    _running["test"] = item.nodeid
    _running["start_mb"] = memory_mb() if MEMORY_LIMIT_MB > 0 else None
    try:
        yield
    finally:
        _running["test"] = None


if os.environ.get("DECOMP_TEST_OFFLOAD") == "1":  # a whole run with the repair families in the proposal subprocess
    from decompnet.app import offload as _offload
    _offload.install()

# The match-function skill has a scripts/mcp.py, and tests put that folder first on sys.path; import the real MCP
# package now so a later `import mcp` in the app never finds the script instead.
import mcp  # noqa: E402,F401


@pytest.fixture(autouse=True)
def _unbuffered_tool_counts(monkeypatch):
    """Tool-call counts are buffered for FLUSH_SECONDS in the app; tests read them straight after a call, so they
    write at once here. A test of the buffer itself sets FLUSH_SECONDS back up."""
    from decompnet.app import tool_policy
    monkeypatch.setattr(tool_policy, 'FLUSH_SECONDS', 0.0)


@pytest.fixture(autouse=True)
def _fresh_kit_lookups():
    """kits.compilers is kept between calls (a project asks it for every file); each test sets up its own copies, so
    none may see the compilers an earlier test's copies gave."""
    from decompnet import kits
    kits.forget()
    yield
    kits.forget()


@pytest.fixture(autouse=True)
def _no_shutdown_deadline_left_behind():
    """A test that runs the app's real quit starts its deadline timer (shutdown_progress.exit_after), which hard-exits
    the process when it fires: left running, it killed whichever parallel test worker it was in minutes later, and
    the whole run hung. Stub server.exit_after in such a test."""
    import threading

    before = {t.ident for t in threading.enumerate() if t.name == 'shutdown-deadline'}
    yield
    left = [t for t in threading.enumerate() if t.name == 'shutdown-deadline' and t.ident not in before]
    assert not left, "this test left the app's quit deadline timer running: stub server.exit_after"
