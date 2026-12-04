import shutil
import subprocess

import pytest


def test_guest_can_leave_room_even_with_stale_overview():
    if not shutil.which("node"):
        pytest.skip("node isn't installed")
    subprocess.run(["node", "tests/gui_room_leave.js"], check=True, capture_output=True, text=True, timeout=20)
