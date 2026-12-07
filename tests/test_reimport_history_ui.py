import shutil
import subprocess
from pathlib import Path

import pytest


def test_reimport_history_browser():
    if not shutil.which('node'):
        pytest.skip('needs node for GUI state checks')
    subprocess.run(['node', 'tests/gui_reimport_history.js'], cwd=Path(__file__).resolve().parents[1],
                   check=True, timeout=30)
