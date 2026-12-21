"""Outside CI a broad test run is refused, so agents run the tests their change affects (tests/conftest.py)."""
import os
import subprocess
import sys
from pathlib import Path

from tests.conftest import MAX_TEST_FILES, refusal

ROOT = Path(__file__).parents[1]


def files(tmp_path, count):
    (tmp_path / "tests").mkdir()
    for i in range(count):
        (tmp_path / "tests" / f"test_{i}.py").write_text("")
    return [f"tests/test_{i}.py" for i in range(count)]


def test_a_folder_or_a_long_list_of_files_is_refused(tmp_path):
    names = files(tmp_path, MAX_TEST_FILES + 1)
    for args in (["."], ["tests"], [str(tmp_path)], names):
        assert "tools/affected_tests.py --run" in refusal(args, tmp_path, {}), args
    assert refusal(names[:MAX_TEST_FILES], tmp_path, {}) == ""
    assert refusal([f"{name}::test_x" for name in names], tmp_path, {}) == ""  # picked tests, not whole files


def test_ci_the_tool_and_a_run_the_user_asked_for_are_not_refused(tmp_path):
    files(tmp_path, MAX_TEST_FILES + 1)
    for env in ({"CI": "true"}, {"DECOMP_TEST_ALL": "1"}, {"DECOMP_TEST_PICKED": "1"}):
        assert refusal(["tests"], tmp_path, env) == ""


def test_the_whole_suite_is_refused_before_anything_is_collected():
    env = {k: v for k, v in os.environ.items() if k not in ("CI", "DECOMP_TEST_ALL", "DECOMP_TEST_PICKED")}
    done = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"], cwd=ROOT, env=env,
                          capture_output=True, text=True, timeout=120)
    assert done.returncode == 4 and "that is for CI" in done.stderr, done.stdout[-2000:] + done.stderr[-2000:]
