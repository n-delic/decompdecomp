"""How agents read a function's state (find_similar, the brief): "not started" only when nobody compiled it
(upstream #314). The engine test in test_app_engine.py runs it on the demo game."""
def test_state_text_reads_every_state():
    from decompnet.network import no_best_text, state_text, tried_brief
    row = lambda status, best, attempts: {"status": status, "best_score": best, "attempts": attempts}  # noqa: E731
    assert state_text(row("matched", 0, 3)) == "matched"
    assert state_text(row("asm", None, 0)) == "set aside"
    assert state_text(row("open", 40, 3)) == "best 40"
    assert state_text(row("open", None, 0)) == "not started" == no_best_text(0)
    assert state_text(row("open", None, 12)) == "12 compiles, no best yet"
    assert tried_brief(row("open", None, 0)) == [] and tried_brief(row("open", 40, 3)) == []
    assert "Tried before: 12 compiles, no best yet" in tried_brief(row("open", None, 12))[1]
