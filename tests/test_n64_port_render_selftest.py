"""The renderer's self-test picture (consoles/n64/render_selftest.py): every cell has the colours its behaviour gives, and
a renderer that loses a behaviour fails the cell that tests it, and only that one."""

from __future__ import annotations

import pytest

from decompnet.consoles.n64 import render_kit, render_selftest
from decompnet.consoles.n64.port import KIT
from tests.n64_render_selftest import check, draw


def test_the_selftest_picture_is_right(tmp_path):
    drawn = draw(tmp_path)
    if drawn is None:
        pytest.skip("no C compiler")
    mem, cells = drawn
    assert check(mem, cells) == []


def test_a_renderer_that_loses_a_behaviour_fails_its_cell(tmp_path):
    """The check is only worth having if it can fail: render.c with G_MODIFYVTX's colour edit removed leaves that cell
    red where it must be green, and the verdict (the card's, via run_selftest) names it and no other."""
    broken = tmp_path / "render.c"
    text = render_kit.RENDER.read_text()
    edit = "if (where == 0x10) v->shade = unpack8888(w1);"
    assert text.count(edit) == 1, "render.c's colour edit moved: point this test at the new line"
    broken.write_text(text.replace(edit, "if (where == 0x10) { /* the colour edit, removed on purpose */ }"))
    result = render_selftest.run_selftest(broken)
    if result is None:
        pytest.skip("no C compiler")
    wrong = [c["name"] for c in result["cells"] if not c["ok"]]
    assert result["ok"] is False and wrong == ["G_MODIFYVTX colour"], wrong
    assert "expected (0, 31, 0)" in next(c for c in result["cells"] if not c["ok"])["detail"]
    assert result["picture"].startswith("data:image/png;base64,")


def test_the_n64_kit_offers_the_selftest_and_it_passes_whole(tmp_path):
    assert KIT.renderer_selftest is not None
    result = KIT.renderer_selftest()
    if result is None:
        pytest.skip("no C compiler")
    assert result["ok"] and all(c["ok"] for c in result["cells"]) and len(result["cells"]) > 10
    assert result["cells"][-1]["name"] == "empty cells"
