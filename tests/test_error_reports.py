"""Crash reports (app/error_reports.py): nothing leaves without a yes, and what leaves names nothing of the user's."""

import json
import logging
import sys

from starlette.testclient import TestClient

from decompnet.app import error_reports, window
from decompnet.app.engine import RomNetwork
from decompnet.app.server import build
from decompnet.network import NetworkError


def _logged(reporter, error, *args):
    logger = logging.getLogger("decompdecomp.test-reports")
    logger.addHandler(reporter)
    try:
        try:
            raise error
        except type(error):
            logger.error("job %s failed: %s", *(args or ("import", "secret game words")))
    finally:
        logger.removeHandler(reporter)
    reporter.waiting.join()


def test_nothing_is_sent_until_the_user_says_yes(tmp_path):
    sent = []
    reporter = error_reports.Reporter(tmp_path, url="https://x.test/report", send=lambda url, data: sent.append(data))
    assert reporter.status() == {"available": True, "enabled": None}
    _logged(reporter, KeyError("a"))
    reporter.choose(False)
    _logged(reporter, KeyError("a"))
    assert not sent
    reporter.choose(True)
    assert error_reports.Reporter(tmp_path, url="u").enabled is True  # remembered
    _logged(reporter, KeyError("a"))
    _logged(reporter, KeyError("a"))  # the same fault again
    _logged(reporter, NetworkError("choose a ROM"))  # not a bug
    assert len(sent) == 1 and sent[0]["type"] == "KeyError"
    assert any("test_error_reports.py" in line for line in sent[0]["trace"].splitlines())


def test_a_report_carries_no_path_quote_value_or_source(tmp_path):
    sent = []
    reporter = error_reports.Reporter(tmp_path, url="u", send=lambda url, data: sent.append(data))
    reporter.choose(True)
    _logged(reporter, OSError("cannot read /Users/sam/My Games/Secret Quest.z64"))
    _logged(reporter, ValueError("no function 'secretBoss' for sam@example.org at C:\\Users\\Sam Smith\\x"))
    text = json.dumps(sent)
    for private in ("sam", "Sam", "Secret", "secret", "raise error"):
        assert private not in text, private
    assert sent[0]["template"] == "job %s failed: %s"


def test_without_an_address_there_is_nothing_to_ask(tmp_path):
    assert error_reports.Reporter(tmp_path, url="").status()["available"] is False


def test_the_choice_is_made_through_the_window(tmp_path):
    home = tmp_path / "home"
    (home / ".decomp").mkdir(parents=True)
    net = RomNetwork(home / ".decomp" / "decomp.db", home)
    mcp, _, security, _ = build(net, home / ".decomp", 6498, "sec")
    client = TestClient(mcp.streamable_http_app(transport_security=security, host="127.0.0.1"),
                        base_url="http://127.0.0.1:6498")
    assert client.get("/api/error-reports").status_code == 401
    client.headers["User-Agent"] = f"{window.TOKEN_AGENT}sec"
    assert client.get("/api/error-reports").json()["enabled"] is None
    answer = client.post("/api/error-reports", json={"enabled": True}, headers={"X-Decomp": "1"})
    assert answer.json()["enabled"] is True
    pages = []
    logging.getLogger().handlers[-1].submit = pages.append
    client.post("/api/log", json={"message": "TypeError: x", "stack": "f@/assets/js/base.js:1:2"}, headers={"X-Decomp": "1"})
    assert pages[0]["type"] == "TypeError"
    assert client.post("/api/error-reports", json={"enabled": "yes"}, headers={"X-Decomp": "1"}).status_code == 400


def test_a_page_error_keeps_the_scripts_name_and_line_only():
    for stack in ("TypeError: x\n    at openGame (http://127.0.0.1:6464/assets/js/pages.js:12:5)",
                  "openGame@http://127.0.0.1:6464/assets/js/pages.js:12:5"):
        data = error_reports.page_report("TypeError: no 'Secret Quest' here", "", stack)
        assert data["type"] == "TypeError" and data["trace"] == "pages.js:12:5 in openGame"
        assert "Secret" not in json.dumps(data) and "6464" not in json.dumps(data)
    data = error_reports.page_report("boom", "http://127.0.0.1:6464/assets/js/base.js:3:1", "")
    assert data["type"] == "JavaScriptError" and data["trace"] == "base.js:3:1"


def test_a_rust_panic_or_crash_is_reported_and_an_ordinary_end_is_not():
    lines = ["thread 'main' panicked at /Users/sam/build/gateway/src/deep_lanes.rs:12:5:",
             "byte index 5 is out of bounds of `int secret_boss(void) {"]
    data = error_reports.rust_report("deep-lanes", lines, -6)
    assert data["type"] == "RustPanic" and data["trace"] == "gateway/src/deep_lanes.rs:12:5"
    assert "secret" not in json.dumps(data) and "sam" not in json.dumps(data)
    assert error_reports.rust_report("gateway", [], -11)["type"] == "RustCrash"
    for code in (0, 1, -9, -15, None):
        assert error_reports.rust_report("gateway", ["decomp-mcp-gateway: closing"], code) is None


def test_a_wrapped_errors_cause_is_reported_without_its_private_words():
    try:
        try:
            raise ValueError("cannot read '/Users/someone/game.z64'")
        except ValueError as error:
            raise RuntimeError("Error executing tool") from error
    except RuntimeError:
        record = logging.LogRecord("decompdecomp", logging.ERROR, __file__, 1, "tool failed", (), sys.exc_info())
    trace = error_reports.report(record)["trace"]
    assert "caused by ValueError: cannot read <text>" in trace and "someone" not in trace


def test_a_full_disk_is_not_a_crash_report_and_its_job_says_what_to_free(tmp_path):
    """A crash report: writing the publishing settings hit ENOSPC. The user frees space; nothing is reported."""
    import errno

    from decompnet.app.support import job_error
    full = OSError(errno.ENOSPC, "No space left on device", str(tmp_path / "public-progress.json.tmp"))
    try:
        raise full
    except OSError:
        record = logging.LogRecord("decompdecomp", logging.ERROR, __file__, 1, "job %s failed", ("x",), sys.exc_info())
    assert error_reports.report(record) is None
    assert job_error(full).startswith(f"Not enough disk space at {tmp_path}.")
    try:
        raise OSError(errno.EMFILE, "Too many open files")
    except OSError:
        record = logging.LogRecord("decompdecomp", logging.ERROR, __file__, 1, "job %s failed", ("x",), sys.exc_info())
    assert error_reports.report(record) is not None  # can be a leak in the app


def test_the_app_quitting_is_not_a_crash_report():
    """Reports at every quit: background work refused by the exiting interpreter, and uvicorn cancelling requests past the
    5 s graceful deadline the app sets. A RuntimeError with other words still reports."""
    def logged(error, name="decompdecomp", msg="machine drafts for %s stopped", args=("x",)):
        try:
            raise error
        except Exception:
            return logging.LogRecord(name, logging.ERROR, __file__, 1, msg, args, sys.exc_info())
    assert error_reports.report(logged(RuntimeError("cannot schedule new futures after interpreter shutdown"))) is None
    assert error_reports.report(logged(TimeoutError(), "uvicorn.error",
                                       "Cancel %s running task(s), timeout graceful shutdown exceeded", (2,))) is None
    assert error_reports.report(logged(RuntimeError("deque mutated during iteration"))) is not None
    assert error_reports.report(logged(TimeoutError(), "uvicorn.error", "Exception in ASGI application", ())) is not None


def test_an_interrupted_deep_lane_is_not_a_crash_report():
    """A report: Ctrl-C reached a deep lane's child, whose KeyboardInterrupt the parent raised as a RuntimeError
    ("Deep search failed"). A lane's other failures still report."""
    from decompnet.app.deep_lanes import LaneFailure

    def lane_failed(remote_type):
        try:
            raise RuntimeError("KeyboardInterrupt") from LaneFailure(remote_type, "KeyboardInterrupt", ["x.py:1 in wait"])
        except RuntimeError:
            return logging.LogRecord("decompdecomp", logging.ERROR, __file__, 1,
                                     "Deep search failed for %s; continuing with other functions", ("f",), sys.exc_info())
    assert error_reports.report(lane_failed("KeyboardInterrupt")) is None
    assert error_reports.report(lane_failed("ValueError")) is not None


def test_an_import_error_keeps_the_code_names_it_failed_on():
    """`cannot import name <text> from <text>` said nothing; the names are code's and where it was read from tells a
    stale install from a missing name."""
    try:
        raise ImportError("cannot import name 'helper' from 'decomprepair.mips_runtime' "
                          "(/Users/someone/app/.venv/lib/python3.12/site-packages/decomprepair/mips_runtime.py)")
    except ImportError:
        record = logging.LogRecord("decompdecomp", logging.ERROR, __file__, 1, "search stopped", (), sys.exc_info())
    said = error_reports.report(record)["message"]
    assert said == "cannot import name helper from decomprepair.mips_runtime (lib/decomprepair/mips_runtime.py)"
    assert error_reports._said(ImportError("cannot import name 'x' from 'a.b' (/home/someone/x.py)")).endswith("(x.py)")


def test_a_closed_terminal_is_not_a_crash_report():
    import errno

    def logged(code, path):
        try:
            exec(compile(f"raise OSError({code}, 'Input/output error')", path, "exec"))
        except OSError:
            return error_reports.report(logging.LogRecord("decompdecomp", logging.CRITICAL, "support.py", 1,
                                                          "uncaught error in thread %s", ("w",), sys.exc_info()))
    writer = "/v/site-packages/textual/drivers/_writer_thread.py"
    assert logged(errno.EIO, writer) is None
    assert logged(errno.EBADF, writer) and logged(errno.EIO, "/v/decompnet/app/x.py")
