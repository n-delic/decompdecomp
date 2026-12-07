"""#windows-consoles: every program the app starts on Windows runs without a console window unless it asks for one."""

import subprocess
import sys

import pytest

import decompnet


@pytest.mark.skipif(sys.platform != "win32", reason="console windows exist only on Windows")
def test_popen_defaults_to_no_window(monkeypatch):
    assert getattr(subprocess.Popen, "_decomp_hidden", False)
    seen = []
    real = subprocess.Popen._execute_child

    def spy(self, *args):
        seen.append(args[8])  # creationflags
        return real(self, *args)

    monkeypatch.setattr(subprocess.Popen, "_execute_child", spy)
    subprocess.run([sys.executable, "-c", "pass"], check=True)
    subprocess.run([sys.executable, "-c", "pass"], check=True, creationflags=subprocess.CREATE_NEW_CONSOLE)
    assert seen[0] & subprocess.CREATE_NO_WINDOW
    assert not seen[1] & subprocess.CREATE_NO_WINDOW


def test_other_systems_untouched():
    if sys.platform == "win32":
        pytest.skip("Windows patches Popen")
    decompnet._hide_console_windows()
    assert not getattr(subprocess.Popen, "_decomp_hidden", False)
