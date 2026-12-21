"""The GUI tests written in JavaScript (tests/gui_*.js) run under node from a Python test that names them. Thirty-one
had no such test, so nothing ran them, and four had gone stale unnoticed (a renamed group, a helper their stand-in page
lacked). Every one that no other test file names runs here."""

import shutil
import subprocess
from pathlib import Path

import pytest

HERE = Path(__file__).parent
NODE = shutil.which("node")
HELPERS = {"gui_scripts.js"}  # read by the tests, not a test


def unwired() -> list[str]:
    named = "".join(path.read_text(encoding="utf-8") for path in HERE.glob("test_*.py") if path.name != Path(__file__).name)
    return sorted(path.name for path in HERE.glob("gui_*.js") if path.name not in named and path.name not in HELPERS)


@pytest.mark.parametrize("script", unwired())
def test_gui_script_no_other_test_runs(script):
    if NODE is None:
        pytest.skip("needs node to run the GUI's scripts")
    done = subprocess.run([NODE, str(HERE / script)], cwd=HERE.parent, capture_output=True, text=True,
                          encoding="utf-8", timeout=120)
    assert done.returncode == 0, done.stderr[-2000:] or done.stdout[-2000:]
