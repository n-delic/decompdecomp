"""The game's guRandom for the port's one draw per retrace (port/idle_random.py): found by the project's name, by library
detection or by the user's confirmation, and registered with the thread glue by a generated file (consoles/n64/port_glue/
threads.c). Driven with the computer's C compiler (skips without one)."""
import shutil
import subprocess
from types import SimpleNamespace

import pytest

from decompnet.consoles.n64.port import GLUE
from decompnet.port import idle_random

CC = shutil.which("cc") or shutil.which("clang") or shutil.which("gcc")


class Store:
    def __init__(self, rows):
        self.rows = rows

    def all(self, sql, *args):
        return self.rows


def project(rows):
    return SimpleNamespace(project_store=lambda _: Store(rows), sdk_functions=lambda _: {})


def detected(monkeypatch, found, confirmed=None):
    monkeypatch.setattr("decompnet.app.sdk_identity.identify", lambda *a, **k: found)
    monkeypatch.setattr("decompnet.port.identities.confirmed", lambda *a: confirmed or {})


def test_a_function_the_project_names_guRandom_is_it(monkeypatch):
    detected(monkeypatch, {})
    rows = [{"id": 1, "name": "guRandom"}, {"id": 2, "name": "func_80001000"}]
    assert idle_random.find(project(rows), {"id": 7}) == "guRandom"


def test_an_unnamed_function_library_detection_names_guRandom_is_found(monkeypatch):
    rows = [{"id": 1, "name": "func_80002B50"}, {"id": 2, "name": "func_80001000"}]
    detected(monkeypatch, {1: {"names": ["guRandom"]}})
    assert idle_random.find(project(rows), {"id": 7}) == "func_80002B50"
    detected(monkeypatch, {}, {2: {"names": ["guRandom"]}})  # a person's confirmation for the port
    assert idle_random.find(project(rows), {"id": 7}) == "func_80001000"


def test_nothing_is_guessed_when_detection_is_silent_ambiguous_or_names_two(monkeypatch):
    rows = [{"id": 1, "name": "func_80002B50"}, {"id": 2, "name": "func_80001000"}]
    detected(monkeypatch, {})
    assert idle_random.find(project(rows), {"id": 7}) is None
    detected(monkeypatch, {1: {"names": ["guRandom", "other"]}})  # a body several routines share
    assert idle_random.find(project(rows), {"id": 7}) is None
    detected(monkeypatch, {1: {"names": ["guRandom"]}, 2: {"names": ["guRandom"]}})
    assert idle_random.find(project(rows), {"id": 7}) is None


def test_the_registration_file_gives_the_glue_the_games_function_before_main(tmp_path):
    text = idle_random.source("func_80002B50")
    assert "port_idle_random_function(func_80002B50)" in text and "constructor" in text
    if CC is None:
        pytest.skip("No C compiler on this computer.")
    game = tmp_path / "game.c"
    game.write_text("#include <stdint.h>\nuint32_t func_80002B50(void) { return 7; }\n")
    reg = tmp_path / idle_random.REGISTER
    reg.write_text(text)
    main = tmp_path / "main.c"
    main.write_text("unsigned long port_idle_random_draws(void); void port_post_event(unsigned);\n"
                    "int main(void) { port_post_event(7); return (int)port_idle_random_draws(); }\n")
    done = subprocess.run([CC, "-std=c11", "-pthread", "-o", str(tmp_path / "m"), str(main), str(game), str(reg),
                           str(GLUE / "threads.c")], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    assert subprocess.run([str(tmp_path / "m")], timeout=30).returncode == 0  # (no game thread pays a draw here)
