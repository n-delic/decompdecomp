"""The renderer's self-test picture (tests/n64_render_selftest.py): every cell has the colours its behaviour gives."""

from __future__ import annotations

from tests.n64_render_selftest import check, draw


def test_the_selftest_picture_is_right(tmp_path):
    drawn = draw(tmp_path)
    if drawn is None:
        import pytest
        pytest.skip("no C compiler")
    mem, cells = drawn
    assert check(mem, cells) == []
