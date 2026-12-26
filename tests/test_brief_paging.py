"""A project-mode brief shows assembly 500 instructions at a time, and get_function reads on from where it's cut.
A function of 1,234 instructions was unwritable: the brief stopped at 500, and helpers had no way to see the rest."""
from unittest.mock import MagicMock

from decompnet.app import tools
from decompnet.app.forkengine import ForkEngine
from decompnet.network import Network

LISTING = [f"insn_{i}" for i in range(1234)]
FN = {"id": 1, "project_id": 1, "name": "long_one", "unit": "u", "size": 4936, "status": "matched",
      "best_source": None}


def page(start: int) -> list[str]:
    """The assembly lines of the brief from `start`, with the engine's project and objdiff stood in for."""
    engine, project = MagicMock(), MagicMock()
    diff = project.diff.return_value
    diff.target_asm.return_value = "\n".join(LISTING)
    diff.literals, diff.match_percent = [], None
    project.unit.return_value.source = project.unit.return_value.scratch = None
    engine.work.return_value = ({}, project, {})
    engine._class_brief.return_value = engine._struct_brief.return_value = []
    engine._debug_brief.return_value = engine._ltcg_brief.return_value = []
    engine._method_brief.return_value = engine._unresolved_lines.return_value = []
    engine.similar.return_value = []
    engine.net.store.all.return_value = []
    engine.net.dependency_brief.return_value = engine.net.notes_for_brief.return_value = []
    engine.net.store.one.return_value = {"slug": "g", "name": "Game"}
    said = ForkEngine.brief(engine, FN, None, "VIEW", asm_start=start)
    body = said.split("```asm\n", 1)[1].split("```", 1)[0]
    return body.splitlines()


def test_first_page_says_how_to_read_on():
    first = page(0)
    assert first[:-1] == LISTING[:500]
    assert first[-1] == '... (734 more instructions: get_function("long_one", asm_start=500))'


def test_later_pages_cover_the_rest_of_a_long_function():
    second, third = page(500), page(1000)
    assert second[:-1] == LISTING[500:1000]
    assert second[-1] == '... (234 more instructions: get_function("long_one", asm_start=1000))'
    assert third == LISTING[1000:]


def test_negative_and_past_end_asm_start():
    assert page(-5) == page(0)
    assert page(2000) == []


def test_get_function_passes_where_to_read_from():
    net = MagicMock()
    tools.HANDLERS["get_function"](net, "agent", "game", function="long_one", asm_start=500)
    net.get_function.assert_called_with("long_one", "game", "agent", 500)
    tools.HANDLERS["get_function"](net, "agent", "game", function="long_one")
    net.get_function.assert_called_with("long_one", "game", "agent", 0)


def test_plain_network_get_function_accepts_asm_start():
    net = object.__new__(Network)
    net._function = MagicMock(return_value=FN)
    called = {}

    def fake_brief(fn, agent, header="VIEW", asm_start=0):
        called.update(fn=fn, agent=agent, header=header, asm_start=asm_start)
        return "ok"

    net._brief = fake_brief
    assert Network.get_function(net, "long_one", "game", None, asm_start=500) == "ok"
    assert called["asm_start"] == 500
