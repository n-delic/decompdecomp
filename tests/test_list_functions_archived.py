"""list_functions leaves out entries a boundary decision archived (gone_mark): an N64 racing game listed four
archived stray-word entries (2-3 instructions each) as open functions nobody had scored, though claim_function
refuses every one of them ("archived outside the detected build")."""
from decompnet.app import tools
from tests.test_claims import _game


def test_archived_entries_are_not_listed_as_open(tmp_path):
    net, _ = _game(tmp_path, [("real", 10, "open"), ("stray", 2, "open"), ("done", 4, "matched")])
    with net.store.tx() as db:
        db.execute("UPDATE functions SET vram=0x80001000+id*16")
        db.execute("UPDATE functions SET gone_mark='padding' WHERE name='stray'")
    agent, _ = net.local_agent("lister")
    opened = tools.call(net, agent, "game", "list_functions", {"status": "open"})
    every = tools.call(net, agent, "game", "list_functions", {"status": "all"})
    assert "real" in opened and "stray" not in opened
    assert "done" in every and "stray" not in every
