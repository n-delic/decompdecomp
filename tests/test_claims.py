"""Which function an agent gets next in a fork: what nobody gave up on, small first, and among functions of about
the same size the one in the file closest to done. A crowd of agents must not spend its time passing the hardest
leftovers around (Mario Party 6: 16 agents, one match, on 326 big functions released again and again)."""

import json
import time

import pytest

from decompnet import network
from decompnet.app.engine import RomNetwork
from decompnet.network import NetworkError


def _ordered_game(tmp_path, kind: str, order: str = ""):
    """A project with functions of different sizes and best scores, in the order the owner chose."""
    net = RomNetwork(tmp_path / "app.db", tmp_path)
    config = {"kind": kind}
    if order:
        config["claim_order"] = order
    with net.store.tx() as db:
        pid = db.execute("INSERT INTO projects(slug,name,description,arch,big_endian,root,config) VALUES(?,?,?,?,?,?,?)",
                         ("game", "Game", "", "mips", 0, str(tmp_path), json.dumps(config))).lastrowid
        # name, instructions, attempts, done with, best score (below 100: near = 99.5%)
        for name, n, attempts, abandons, score in [
                ("tiny", 4, 2, 0, 350), ("fresh", 8, 0, 0, None), ("near", 100, 2, 0, 50),
                ("medium", 50, 1, 1, 1200), ("big", 400, 3, 0, 8000), ("fresh_big", 200, 0, 0, None)]:
            db.execute("INSERT INTO functions(project_id,name,size,n_insns,status,unit,attempts,abandons,best_score) "
                       "VALUES(?,?,?,?,?,?,?,?,?)",
                       (pid, name, n * 4, n, "open", "a", attempts, abandons, score))
    return net


@pytest.mark.parametrize("kind", ["rom", "fork"])
def test_a_function_with_no_bytes_is_never_handed_to_an_agent(tmp_path, kind):
    """#297: a size-0 function was the smallest in the queue, so every agent got it, failed, released it, and got it
    again. It isn't claimable by name either, and an agent still holding an old claim on one moves to real work."""
    net = RomNetwork(tmp_path / "app.db", tmp_path)
    with net.store.tx() as db:
        pid = db.execute("INSERT INTO projects(slug,name,description,arch,big_endian,root,config) VALUES(?,?,?,?,?,?,?)",
                         ("game", "Game", "", "mips", 0, str(tmp_path), json.dumps({"kind": kind}))).lastrowid
        empty = db.execute("INSERT INTO functions(project_id,name,size,n_insns,status,unit) VALUES(?,?,?,?,?,?)",
                           (pid, "empty", 0, 1, "open", "a")).lastrowid
        db.execute("INSERT INTO functions(project_id,name,size,n_insns,status,unit) VALUES(?,?,?,?,?,?)",
                   (pid, "real", 40, 10, "open", "a"))
        first, _ = net.local_agent("first")
        now = time.time()
        db.execute("INSERT INTO claims VALUES(?,?,?,?)", (empty, first.id, now, now + net.claim_ttl))
    assert net.claim_row(first, "game", None, "easiest")["name"] == "real"
    second, _ = net.local_agent("second")
    with pytest.raises(NetworkError, match="no bytes"):
        net.claim_row(second, "game", "empty")


@pytest.mark.parametrize("kind", ["rom", "fork"])
def test_a_function_with_no_recorded_size_is_still_claimable(tmp_path, kind):
    """Project-mode rows can have their size from the project's build rather than the database. NULL means "not
    recorded", not "no bytes": #297's zero-size filters must not make such a function unclaimable."""
    net = RomNetwork(tmp_path / "app.db", tmp_path)
    with net.store.tx() as db:
        pid = db.execute("INSERT INTO projects(slug,name,description,arch,big_endian,root,config) VALUES(?,?,?,?,?,?,?)",
                         ("game", "Game", "", "mips", 0, str(tmp_path), json.dumps({"kind": kind}))).lastrowid
        db.execute("INSERT INTO functions(project_id,name,size,n_insns,status,unit) VALUES(?,?,NULL,10,'open','a')",
                   (pid, "unknown_size"))
    first, _ = net.local_agent("first")
    assert net.claim_row(first, "game", None, "easiest")["name"] == "unknown_size"
    net.release(first, "unknown_size", "", "game")
    second, _ = net.local_agent("second")
    assert net.claim_row(second, "game", "unknown_size")["name"] == "unknown_size"


@pytest.mark.parametrize("kind", ["rom", "fork"])
@pytest.mark.parametrize("order, expected", [("easiest", "tiny"), ("hardest", "big"), ("closest", "near"),
                                             ("untried", "fresh")])
def test_the_projects_claim_order_chooses_the_next_function(tmp_path, kind, order, expected):
    """The owner's setting, ROM and project mode alike, whatever strategy the helper would have used."""
    net = _ordered_game(tmp_path, kind, order)
    agent, _ = net.local_agent("helper")
    against = "hardest" if order != "hardest" else "easiest"  # no setting: this one would pick something else
    assert net.claim_row(agent, "game", None, against)["name"] == expected


@pytest.mark.parametrize("kind", ["rom", "fork"])
def test_the_projects_claim_order_overrides_the_agents_strategy_but_not_a_named_function(tmp_path, kind):
    net = _ordered_game(tmp_path, kind, "hardest")
    first, _ = net.local_agent("first")
    assert net.claim_row(first, "game", None, "easiest")["name"] == "big"
    second, _ = net.local_agent("second")
    assert net.claim_row(second, "game", "tiny")["name"] == "tiny"  # by name: at once


@pytest.mark.parametrize("kind", ["rom", "fork"])
def test_untried_takes_every_function_nobody_compiled_before_the_smallest_tried(tmp_path, kind):
    """A first pass over everything before polishing near misses, then easiest's order."""
    net = _ordered_game(tmp_path, kind, "untried")
    order = []
    for k in range(3):
        agent, _ = net.local_agent(f"a{k}")
        order.append(net.claim_row(agent, "game", None, "hardest")["name"])
    assert order == ["fresh", "fresh_big", "tiny"]


def test_fresh_small_functions_first_and_files_close_to_done_among_equals(tmp_path):
    net = RomNetwork(tmp_path / "app.db", tmp_path)
    with net.store.tx() as db:
        pid = db.execute("INSERT INTO projects(slug,name,description,arch,big_endian,root,config) VALUES(?,?,?,?,?,?,?)",
                         ("game", "Game", "", "ppc", 1, str(tmp_path), json.dumps({"kind": "rom"}))).lastrowid
        rows = [("leftover", "a", 12, 3), ("big_fresh", "b", 400, 0), ("small_in_big_file", "c", 20, 0),
                ("small_in_done_file", "d", 22, 0), ("tiny", "c", 4, 0)]
        rows += [(f"other_{i}", "c", 300, 0) for i in range(5)]  # file c has lots left; file d only one
        for name, unit, n, abandons in rows:
            db.execute("INSERT INTO functions(project_id,name,size,n_insns,status,unit,abandons) VALUES(?,?,?,?,?,?,?)",
                       (pid, name, n * 4, n, "open", unit, abandons))
    order = []
    for k in range(len(rows)):
        agent, _ = net.local_agent(f"a{k}")
        order.append(net.claim_row(agent, "game", None, "finish")["name"])
    # 4 and 22 instructions are about the same size: the file with one function left goes first
    assert order[:3] == ["small_in_done_file", "tiny", "small_in_big_file"], order
    assert order[-1] == "leftover" and order.index("big_fresh") < order.index("leftover"), order


def test_a_function_just_released_waits_before_the_next_agent_gets_it(tmp_path, monkeypatch):
    """Issue #19: a released function goes to the back of the queue for every agent for a while; it comes when
    nothing else is left, or at once when asked for by name. Near-misses come given up on least first."""
    from decompnet import network

    net = RomNetwork(tmp_path / "app.db", tmp_path)
    with net.store.tx() as db:
        pid = db.execute("INSERT INTO projects(slug,name,description,arch,big_endian,root,config) VALUES(?,?,?,?,?,?,?)",
                         ("game", "Game", "", "ppc", 1, str(tmp_path), json.dumps({"kind": "rom"}))).lastrowid
        # "small" has twins: one release alone doesn't move it down (twins come first until given up on twice)
        for name, n, score, abandons, boost in [("small", 4, None, 0, 3), ("next", 8, None, 0, 0),
                                                ("stuck", 50, 4, 3, 0), ("near", 50, 30, 1, 0)]:
            db.execute("INSERT INTO functions(project_id,name,size,n_insns,status,unit,best_score,abandons,boost) "
                       "VALUES(?,?,?,?,?,?,?,?,?)", (pid, name, n * 4, n, "open", "a", score, abandons, boost))
    a, _ = net.local_agent("a")
    b, _ = net.local_agent("b")
    assert net.claim_row(a, "game", None, "easiest")["name"] == "small"
    net.release(a, "small", "", "game")
    assert net.claim_row(b, "game", None, "easiest")["name"] == "next"  # not the one a just gave up on
    net.release(b, "next", "", "game")
    c, _ = net.local_agent("c")
    assert net.claim_row(c, "game", None, "closest")["name"] == "near"  # given up on once beats three times
    d, _ = net.local_agent("d")
    assert net.claim_row(d, "game", None, "easiest")["name"] == "stuck"  # what wasn't just released
    e, _ = net.local_agent("e")
    assert net.claim_row(e, "game", None, "easiest")["name"] == "small"  # nothing else: the cooling one after all
    f, _ = net.local_agent("f")
    assert net.claim_row(f, "game", "next")["name"] == "next"  # by name: at once
    monkeypatch.setattr(network, "RELEASE_COOLDOWN", 0)
    for g in (e, f):
        net.release(g, net.store.one("SELECT f.name FROM claims c JOIN functions f ON f.id=c.function_id "
                                     "WHERE c.agent_id=?", g.id)["name"], "", "game")
    h, _ = net.local_agent("h")
    assert net.claim_row(h, "game", None, "easiest")["name"] == "small"  # the wait is over: the usual order


def test_a_released_function_goes_to_another_model_family_first(tmp_path):
    """Only 5.5% of released functions ever matched later, and another try by the same model mostly fails the same
    way: a function a DeepSeek helper released waits for helpers of another model (after the usual pause), and for
    DeepSeek helpers until the shared header or the compiler changes."""
    net = RomNetwork(tmp_path / "app.db", tmp_path)
    with net.store.tx() as db:
        pid = db.execute("INSERT INTO projects(slug,name,description,arch,big_endian,root,config) VALUES(?,?,?,?,?,?,?)",
                         ("game", "Game", "", "mips", 0, str(tmp_path), json.dumps({"kind": "rom"}))).lastrowid
        for name in ("f0", "f1"):
            db.execute("INSERT INTO functions(project_id,name,size,n_insns,status,unit) VALUES(?,?,?,?,?,?)",
                       (pid, name, 16, 4, "open", ""))
    a, _ = net.local_agent("opencode-deepseek-v4.1-flash-1")
    b, _ = net.local_agent("api-deepseek-chat-1")
    c, _ = net.local_agent("claude-opus-1")
    assert {network.model_family(x.name) for x in (a, b)} == {"deepseek"} and network.model_family(c.name) == "claude"
    assert net.claim_row(a, "game")["name"] == "f0"
    net.release(a, "f0", "", "game")
    with net.store.tx() as db:  # long ago: the pause for everybody is over
        db.execute("UPDATE events SET created_at=1 WHERE kind='release'")
    assert net.claim_row(b, "game")["name"] == "f1"  # the same family: something else
    assert net.claim_row(c, "game")["name"] == "f0"  # another family: at once
    net.release(c, "f0", "", "game")
    net.release(b, "f1", "", "game")
    with net.store.tx() as db:
        db.execute("UPDATE events SET created_at=1 WHERE kind='release'")
        net._event(db, pid, None, "context", "v2: a struct the function uses")
    d, _ = net.local_agent("api-deepseek-chat-2")
    assert net.claim_row(d, "game")["name"] == "f0"  # the header changed: the usual order


def test_one_files_edit_doesnt_bring_back_what_the_family_gave_up_on(tmp_path):
    """An edit of one unit's source file is a "source" event, not "context": overnight on a game thousands of them
    put every function a model family gave up on back in that family's queue every few seconds."""
    net = RomNetwork(tmp_path / "app.db", tmp_path)
    with net.store.tx() as db:
        pid = db.execute("INSERT INTO projects(slug,name,description,arch,big_endian,root,config) VALUES(?,?,?,?,?,?,?)",
                         ("game", "Game", "", "x86", 0, str(tmp_path), json.dumps({"kind": "rom"}))).lastrowid
        for name, n in (("f0", 4), ("f1", 40)):
            db.execute("INSERT INTO functions(project_id,name,size,n_insns,status,unit) VALUES(?,?,?,?,?,?)",
                       (pid, name, n * 4, n, "open", ""))
    a, _ = net.local_agent("claude-haiku-1")
    assert net.claim_row(a, "game")["name"] == "f0"
    net.release(a, "f0", "", "game")
    with net.store.tx() as db:
        db.execute("UPDATE events SET created_at=1 WHERE kind='release'")
        net._event(db, pid, None, "source", "src/a.cpp: a struct for f9")
    b, _ = net.local_agent("claude-haiku-2")
    assert net.claim_row(b, "game")["name"] == "f1"


def test_twins_given_up_on_wait_by_size_like_any_function(tmp_path):
    """A twin's value per instruction counts only while twins come first (given up on less than twice): counted for
    every twin, two-instruction twins no C compiles to came before every untried function, back to a new agent each
    time their release pause ended."""
    net = RomNetwork(tmp_path / "app.db", tmp_path)
    with net.store.tx() as db:
        pid = db.execute("INSERT INTO projects(slug,name,description,arch,big_endian,root,config) VALUES(?,?,?,?,?,?,?)",
                         ("game", "Game", "", "x86", 0, str(tmp_path), json.dumps({"kind": "rom"}))).lastrowid
        for name, n, abandons, boost in (("thunk", 2, 8, 14), ("fresh", 40, 0, 0), ("fresh_twin", 30, 0, 2)):
            db.execute("INSERT INTO functions(project_id,name,size,n_insns,status,unit,abandons,boost) "
                       "VALUES(?,?,?,?,?,?,?,?)", (pid, name, n * 4, n, "open", "a", abandons, boost))
    order = [net.claim_row(net.local_agent(f"a{k}")[0], "game", None, "easiest")["name"] for k in range(3)]
    assert order == ["fresh_twin", "fresh", "thunk"], order


def test_the_part_of_the_game_where_matches_happen_comes_first(tmp_path):
    """GTA San Andreas: small functions matched 19-28% of the time in most of the game, 87% in one part; a part where
    agents keep failing (another compiler, mostly) waits until the rest is done."""
    net = RomNetwork(tmp_path / "app.db", tmp_path)
    good, bad, fresh = 0x100000, 0x100000 + network.REGION_BYTES, 0x100000 + 2 * network.REGION_BYTES
    with net.store.tx() as db:
        pid = db.execute("INSERT INTO projects(slug,name,description,arch,big_endian,root,config) VALUES(?,?,?,?,?,?,?)",
                         ("game", "Game", "", "mips", 0, str(tmp_path), json.dumps({"kind": "rom"}))).lastrowid
        rows = [(f"good_done_{i}", good + 0x100 * i, "matched", 1) for i in range(20)]
        rows += [(f"bad_tried_{i}", bad + 0x100 * i, "open", 3) for i in range(30)]
        rows += [("good_open", good + 0x8000, "open", 0), ("bad_twin", bad + 0x9000, "open", 0),
                 ("fresh_open", fresh, "open", 0)]
        for name, vram, status, attempts in rows:  # a twin in the failing part: it would fail the same way
            db.execute("INSERT INTO functions(project_id,name,size,n_insns,status,vram,attempts,boost) VALUES(?,?,?,?,?,?,?,?)",
                       (pid, name, 40, 10, status, vram, attempts, int(name == "bad_twin")))
    order = [net.claim_row(net.local_agent(f"a{k}")[0], "game", None, "easiest")["name"] for k in range(3)]
    # the part where matches happen, then one nobody tried yet (it counts as the game's average), the failing part last
    assert order[:2] == ["good_open", "fresh_open"] and order[2].startswith("bad_"), order


def test_functions_given_up_on_go_to_the_strongest_model_at_work(tmp_path):
    """Model routing: on an N64 game free models matched 14-25% of what they claimed, stronger ones 42-77%, and
    each got the functions the others gave up on. A weak model at work beside a strong one leaves functions given up
    on 3 times to it, and the strong one takes those first; with nothing else left the weak one still gets them."""
    import time

    net = RomNetwork(tmp_path / "app.db", tmp_path)
    strong, _ = net.local_agent("claude-sonnet-1")
    weak, _ = net.local_agent("opencode-beam-free-1")
    with net.store.tx() as db:
        pid = db.execute("INSERT INTO projects(slug,name,description,arch,big_endian,root,config) VALUES(?,?,?,?,?,?,?)",
                         ("game", "Game", "", "mips", 1, str(tmp_path), json.dumps({"kind": "rom"}))).lastrowid
        for name, n, abandons in [("hard", 4, 3), ("tried", 40, 2), ("fresh", 60, 0)]:
            db.execute("INSERT INTO functions(project_id,name,size,n_insns,status,unit,abandons) VALUES(?,?,?,?,?,?,?)",
                       (pid, name, n * 4, n, "open", "a", abandons))
        for agent, won in ((strong, 15), (weak, 2)):  # 20 claims each, this many matched
            for i in range(20):
                db.execute("INSERT INTO events(project_id,agent_id,kind,detail,created_at) VALUES(?,?,?,?,?)",
                           (pid, agent.id, "claim", f"old_{agent.id}_{i}", time.time()))
            for i in range(won):
                db.execute("INSERT INTO functions(project_id,name,size,n_insns,status,unit,matched_agent_id) "
                           "VALUES(?,?,?,?,?,?,?)", (pid, f"won_{agent.id}_{i}", 40, 10, "matched", "a", agent.id))
    assert net.claim_row(weak, "game", None, "easiest")["name"] == "fresh"  # given up on less, or not at all, first
    net.release(weak, "fresh", "", "game")
    assert net.claim_row(weak, "game", None, "easiest")["name"] == "tried"  # not "hard": that's the strong one's
    assert net.claim_row(strong, "game", None, "easiest")["name"] == "hard"  # the escalated one first
    net.release(weak, "tried", "", "game")
    net.release(strong, "hard", "", "game")
    with net.store.tx() as db:
        db.execute("UPDATE functions SET status='matched' WHERE name IN ('fresh', 'tried')")
    other, _ = net.local_agent("opencode-beam-free-2")  # the same weak model: only "hard" is left, so it gets it
    assert net.claim_row(other, "game", None, "easiest")["name"] == "hard"


def test_once_every_function_was_given_up_on_a_weak_model_keeps_the_less_tried_half(tmp_path):
    """On an Xbox game every one of 1,146 open functions had been given up on 5 or more times, so the weak model fell
    back to the whole queue: 3,183 claims for 10 matches in a night. The line moves to the median instead."""
    import time

    net = RomNetwork(tmp_path / "app.db", tmp_path)
    strong, _ = net.local_agent("claude-opus-1")
    weak, _ = net.local_agent("claude-haiku-1")
    with net.store.tx() as db:
        pid = db.execute("INSERT INTO projects(slug,name,description,arch,big_endian,root,config) VALUES(?,?,?,?,?,?,?)",
                         ("game", "Game", "", "x86", 0, str(tmp_path), json.dumps({"kind": "rom"}))).lastrowid
        # the smallest is the most given up on: "easiest" would hand it to the weak model first
        for name, n, abandons in [("worst", 4, 25), ("bad", 10, 13), ("less", 40, 6), ("least", 60, 5)]:
            db.execute("INSERT INTO functions(project_id,name,size,n_insns,status,unit,abandons) VALUES(?,?,?,?,?,?,?)",
                       (pid, name, n * 4, n, "open", "a", abandons))
        for agent, won in ((strong, 15), (weak, 1)):
            for i in range(20):
                db.execute("INSERT INTO events(project_id,agent_id,kind,detail,created_at) VALUES(?,?,?,?,?)",
                           (pid, agent.id, "claim", f"old_{agent.id}_{i}", time.time()))
            for i in range(won):
                db.execute("INSERT INTO functions(project_id,name,size,n_insns,status,unit,matched_agent_id) "
                           "VALUES(?,?,?,?,?,?,?)", (pid, f"won_{agent.id}_{i}", 40, 10, "matched", "a", agent.id))
    assert net.claim_row(weak, "game", None, "easiest")["name"] == "less"  # median 6: "worst" and "bad" aren't its
    assert net.claim_row(strong, "game", None, "easiest")["name"] == "worst"  # the most given up on, first
    net.release(weak, "less", "", "game")
    other, _ = net.local_agent("claude-haiku-2")
    assert net.claim_row(other, "game", None, "easiest")["name"] == "least"


def _one_function_game(tmp_path, name="piece"):
    net = RomNetwork(tmp_path / "app.db", tmp_path)
    with net.store.tx() as db:
        pid = db.execute("INSERT INTO projects(slug,name,description,arch,big_endian,root,config) VALUES(?,?,?,?,?,?,?)",
                         ("game", "Game", "", "ppc", 1, str(tmp_path),
                          json.dumps({"kind": "rom", "rom": {}, "compiler": {"toolchain": "gcc-2.7.2-kmc", "flags": []}}))).lastrowid
        db.execute("INSERT INTO functions(project_id,name,size,n_insns,status,unit) VALUES(?,?,?,?,?,?)",
                   (pid, name, 4, 1, "open", "a"))
    return net


def test_a_function_agents_of_two_models_agree_no_c_makes_is_set_aside(tmp_path):
    """On a DS game five to seven agents in turn took each piece of another function, found no C makes it and gave
    it back with a note that changed nothing. Their verdict counts now: three agents of two models agreeing set it
    aside (status asm, the reason on its page, red in the map), and the user can give it back."""
    net = _one_function_game(tmp_path)
    status = lambda: net.store.one("SELECT status FROM functions WHERE name='piece'")["status"]  # noqa: E731

    def verdict(name):
        agent, _ = net.local_agent(name)
        net.claim_row(agent, "game", "piece")
        return net.release(agent, "piece", "a lone pop {r4, pc}: the tail of the function before", "game", not_c=True)

    assert "1 of 3 agents" in verdict("opencode-beam-free-1")
    assert "2 of 3 agents" in verdict("opencode-beam-free-2")
    assert "1 of 2 models" in verdict("opencode-beam-free-3") and status() == "open"  # one model's blind spot
    assert "set aside now" in verdict("claude-sonnet-5-5-1") and status() == "asm"
    row = net.function_map("game")[0]
    page = network.set_aside(net.store.one("SELECT * FROM functions WHERE name='piece'"))  # function_detail's
    assert row["not_c"] and page["not_c"] and "4 agents" in page["set_aside"]
    assert net.summary("game")["set_aside"] == 1 and net.summary("game")["set_aside_bytes"] == 4  # out of its %
    assert any(e["kind"] == "not_c" for e in net.store.all("SELECT kind FROM events"))
    agent, _ = net.local_agent("claude-sonnet-5-5-2")
    try:
        net.claim_row(agent, "game", "piece")
        raise AssertionError("a set-aside function handed out")
    except network.NetworkError as e:
        assert "set aside" in str(e) and "4 agents" in str(e)
    with net.store.tx() as db:
        db.execute("UPDATE functions SET status='open'")
    net.claim_row(agent, "game", "piece")
    try:
        net.release(agent, "piece", "", "game", not_c=True)
        raise AssertionError("a verdict without a reason")
    except network.NetworkError as e:
        assert "why" in str(e)


def test_an_agent_isnt_handed_back_what_it_said_no_c_makes_and_the_user_hears_when_only_that_is_left(tmp_path):
    """Two agents of one model claimed an x86 demo's last function, a hand-written float-to-int helper, a dozen times
    between them, each time writing that no C makes it: one model never reaches NOT_C_MODELS, and once an agent's
    run started again its own release no longer kept it off. Its verdict does now; when every open function is
    waiting on such a verdict, the agent is told to stop and the user is told (once) to set it aside."""
    net = _one_function_game(tmp_path)
    first, _ = net.local_agent("claude-opus-5-5-1")
    second, _ = net.local_agent("claude-opus-5-5-2")
    for agent in (first, second):
        net.claim_row(agent, "game", "piece")
        net.release(agent, "piece", "fistp on an st(0) it never loads: hand-written", "game", not_c=True)
        with net.store.tx() as db:  # (its run starts again: its own recent releases no longer keep it off)
            net._event(db, 1, agent.id, "freed", "")
    assert net.claim_row(first, "game", None, "easiest") is None
    said = net.nothing_to_claim(first, net.project_row("game"))
    assert "1 you said no C makes: piece" in said and "Stop working on this project" in said
    net.nothing_to_claim(second, net.project_row("game"))  # (asked again: told once)
    told = net.store.all("SELECT detail FROM events WHERE kind='not_c'")
    assert len(told) == 1 and told[0]["detail"].startswith("piece: waiting for you. 2 agents (claude-opus-5-5)")
    other, _ = net.local_agent("claude-sonnet-5-5-1")  # another model can still look
    assert net.claim_row(other, "game", None, "easiest")["name"] == "piece"
    # and when it released the function for now, it isn't told to stop: its verdict is the one they wait for
    net.release(other, "piece", "", "game")
    assert net.claim_row(other, "game", None, "easiest") is None
    said = net.nothing_to_claim(other, net.project_row("game"))
    assert "Stop working on this project" not in said and "you released yourself" in said, said


def test_a_set_aside_function_the_user_gives_back_stays_open(tmp_path, monkeypatch):
    """Reopen: the agents' verdicts are forgotten, and no later check sets it aside again."""
    from decompnet.app import twins

    net = _one_function_game(tmp_path)
    with net.store.tx() as db:
        db.execute("UPDATE functions SET status='asm', target=?, meta=? WHERE name='piece'",
                   (b"\x10\x80\xbd\xe8", json.dumps({"asm_code": "3 agents found no C makes it", "not_c": {"a-1": {}}})))
    net.reopen("piece", "game")
    row = net.store.one("SELECT status, meta FROM functions WHERE name='piece'")
    assert row["status"] == "open" and json.loads(row["meta"]) == {"reopened": True}
    monkeypatch.setattr(type(net.console(net.project_row("game"))), "asm_reason", lambda self, code: "hand-written")
    assert twins.Twins(net).set_aside_asm(net.project_row("game")) == 0
    assert net.store.one("SELECT status FROM functions WHERE name='piece'")["status"] == "open"


def test_check_again_looks_at_a_project_with_what_this_version_knows(tmp_path, monkeypatch):
    """Check again (and before helpers start, once after each update): the console's work for older projects runs,
    code no compiler makes is set aside, and the project's feed says so; a project this version checked already
    isn't checked again before helpers start."""
    from decompnet import __version__

    net = _one_function_game(tmp_path)
    console = type(net.console(net.project_row("game")))
    ran = []
    def on_start(self, net, slug, log=print):
        ran.append(slug)
        if len(ran) == 2:  # the console's own work, said in the feed, is in the answer too
            with net.store.tx() as db:
                net._event(db, 1, None, "analysis", "8 pieces of functions joined")
    monkeypatch.setattr(console, "on_start", on_start)
    monkeypatch.setattr(console, "asm_reason", lambda self, code: "a piece cut out of another function")
    assert net.recheck("game") == "1 more function set aside, as no C makes them" and ran == ["game"]
    assert net.cfg(net.project_row("game"))["checked"] == __version__
    assert net.store.one("SELECT status FROM functions WHERE name='piece'")["status"] == "asm"
    assert "set aside" in net.store.one("SELECT detail FROM events WHERE kind='analysis'")["detail"]
    assert net.recheck("game", only_if_updated=True) is None and ran == ["game"]  # this version did it already
    assert net.recheck("game") == "8 pieces of functions joined" and ran == ["game", "game"]  # the button: always
    assert net.recheck("game") == "nothing new"


def test_agents_notes_that_agree_no_c_makes_a_function_set_it_aside(tmp_path):
    """Before release_function took a verdict, agents said so in notes: on a DS game six agents in turn wrote that a
    runtime helper with `clz` was hand-written assembly. Check again reads them: three agents of two models agreeing
    set it aside. A note about flags doesn't count ("flag-blocked" code may match with other flags), nor one model
    alone, nor the notes on a function the user gave back."""
    net = _one_function_game(tmp_path)
    with net.store.tx() as db:
        db.execute("INSERT INTO functions(project_id,name,size,n_insns,status,unit) SELECT project_id, 'flagged', 4, 1, "
                   "'open', 'a' FROM functions")
    fid = {r["name"]: r["id"] for r in net.store.all("SELECT id, name FROM functions")}

    def note(agent_name, function, text):
        agent, _ = net.local_agent(agent_name)
        with net.store.tx() as db:
            db.execute("INSERT INTO notes(project_id,function_id,agent_id,text,created_at) VALUES(1,?,?,?,0)",
                       (fid[function], agent.id, text))

    note("opencode-beam-free-1", "piece", "Hand-written ARM runtime helper, not expressible in C.")
    note("opencode-beam-free-2", "piece", "Agree: hand-written asm (inline clz). Skip.")
    assert net.not_c_from_notes("game") == 0  # one model
    note("claude-sonnet-5-5-1", "piece", "No C can produce it: the loop reuses the flags of the entry cmp.")  # the CPU's
    for i, model in enumerate(("opencode-beam-free", "opencode-glm", "claude-sonnet-5-5")):
        note(f"{model}-{i + 5}", "flagged", "Flag-blocked: no C can produce it with the project's flags.")
    assert net.not_c_from_notes("game") == 1
    row = net.store.one("SELECT status, meta FROM functions WHERE name='piece'")
    assert row["status"] == "asm" and "said in their notes" in json.loads(row["meta"])["asm_code"]
    assert net.store.one("SELECT status FROM functions WHERE name='flagged'")["status"] == "open"
    net.reopen("piece", "game")
    assert net.not_c_from_notes("game") == 0  # given back: its old notes don't set it aside again
    # notes from before pieces were joined to it were about a piece: they don't count after the join
    with net.store.tx() as db:
        db.execute("UPDATE functions SET status='open', meta='{}' WHERE name='piece'")
        db.execute("UPDATE notes SET created_at=1")
    note("decompdecomp", "piece", "decompdecomp joined piece2 to this function: it's the whole function now")
    with net.store.tx() as db:
        db.execute("UPDATE notes SET created_at=2 WHERE agent_id=(SELECT id FROM agents WHERE name='decompdecomp')")
    assert net.not_c_from_notes("game") == 0


def test_a_function_gone_from_the_build_is_neither_on_the_map_nor_in_the_totals(tmp_path):
    """A piece joined to its function keeps its row (gone, status nosource) for its attempts and notes: it showed on
    the map as a function still to do, and its bytes counted twice, in it and in the function it's part of. A
    function with no source file yet that is in the build still counts (a whole program's library code)."""
    net = _one_function_game(tmp_path)
    with net.store.tx() as db:
        db.execute("INSERT INTO functions(project_id,name,size,n_insns,status,unit,meta) SELECT project_id, 'joined', 4, "
                   "1, 'nosource', 'a', '{\"gone\": 1}' FROM functions")
    assert [r["name"] for r in net.function_map("game")] == ["piece"]
    assert net.summary("game")["functions"] == 1 and net.summary("game")["bytes"] == 4


def test_the_ways_agents_say_no_c_makes_a_function():
    """Wordings from a user's projects that mean no C makes the code, and ones that don't: a hedge, a function that's
    only hard, or code that may match with other compiler flags."""
    from decompnet.network import FLAG_NOTE, NOT_C_NOTE

    says = ["Agrees with earlier notes: hand-written SDK asm (ldmia/stmia r2-r9).", "Not C-expressible per prior notes.",
            "No plain C reproduces the branch-pair + post-index form.", "Not reachable with C under mwcc.",
            "Unmatchable in C per notes. Skip.", "No C can produce it: the loop reuses the flags of the entry cmp."]
    not_said = ["Probably the SDK's MTX_Copy43.", "Hard: 3 agents failed, try a do-while.", "Released, no C attempt.",
                "Any C version of it emits a call."]
    flags = "Flag-blocked: no C can produce it with the project's flags."
    assert all(NOT_C_NOTE.search(s) and not FLAG_NOTE.search(s) for s in says)
    assert not any(NOT_C_NOTE.search(s) for s in not_said) and FLAG_NOTE.search(flags)


def _game(tmp_path, functions):
    """A ROM-kind project with these (name, n_insns, status) functions."""
    net = RomNetwork(tmp_path / "app.db", tmp_path)
    with net.store.tx() as db:
        pid = db.execute("INSERT INTO projects(slug,name,description,arch,big_endian,root,config) VALUES(?,?,?,?,?,?,?)",
                         ("game", "Game", "", "ppc", 1, str(tmp_path), json.dumps({"kind": "rom"}))).lastrowid
        for name, n, status in functions:
            db.execute("INSERT INTO functions(project_id,name,size,n_insns,status,unit) VALUES(?,?,?,?,?,?)",
                       (pid, name, n * 4, n, status, "a"))
    return net, pid


def _held(net, agent):
    row = net.store.one("SELECT f.name FROM claims c JOIN functions f ON f.id=c.function_id WHERE c.agent_id=?", agent.id)
    return row and row["name"]


def test_helpers_reused_by_name_claim_again_after_the_app_restarts(tmp_path):
    """On a demo fork four Haiku helpers found nothing to claim among ten open functions, while a new Opus helper claimed
    at once. Their names (reused across runs) had released those functions in earlier runs, and the rest were still
    held by helpers that died when the app was updated."""
    import time

    net, pid = _game(tmp_path, [("done", 4, "matched"), ("f1", 4, "open"), ("f2", 6, "open"), ("f3", 8, "open")])
    haiku1, _ = net.local_agent("claude-haiku-1")
    haiku2, _ = net.local_agent("claude-haiku-2")
    chat = net.authenticate(net.register_agent("elsewhere", "you", origin="cli"))  # an agent over MCP, on its own
    for name in ("f1", "f2"):  # given up on by haiku-1 in an earlier run
        assert net.claim_row(haiku1, "game", name)["name"] == name
        net.release(haiku1, name, "too hard for me", "game")
    with net.store.tx() as db:
        db.execute("UPDATE events SET created_at=created_at-3600 WHERE kind='release'")
    assert net.claim_row(haiku2, "game", "f3")["name"] == "f3"  # then the app stopped with haiku-2 on f3
    assert net.claim_row(chat, "game", "f2")["name"] == "f2"  # the user's own agent, which runs on its own

    assert net.release_local_claims("the app restarted") == ["f3"]  # the app starting again
    assert _held(net, haiku2) is None and _held(net, chat) == "f2"  # an agent elsewhere keeps its lease
    note = net.store.one("SELECT text FROM notes WHERE function_id=(SELECT id FROM functions WHERE name='f3')")
    assert "its agent stopped (the app restarted)" in note["text"]
    assert net.store.one("SELECT abandons FROM functions WHERE name='f3'")["abandons"] == 0  # nobody gave up on it

    assert net.claim_row(haiku1, "game", None)["name"] == "f3"  # the function it hasn't tried first
    net.release(haiku1, "f3", "", "game")
    # what it released in an earlier run comes after all, rather than nothing
    assert net.claim_row(haiku1, "game", None)["name"] == "f1"
    assert time.time() - net.store.one("SELECT MAX(created_at) AS t FROM events WHERE kind='freed'")["t"] < 60


def test_an_agent_doesnt_get_back_what_it_just_released_until_its_run_ends(tmp_path):
    net, _ = _game(tmp_path, [("x", 4, "open")])
    a, _ = net.local_agent("a")
    assert net.claim_row(a, "game", None)["name"] == "x"
    net.release(a, "x", "", "game")
    assert net.claim_row(a, "game", None) is None
    net.release_stopped([a.id], "it was stopped")  # its helper stopped: the next run starts afresh
    assert net.claim_row(a, "game", None)["name"] == "x"


def test_nothing_to_claim_says_who_holds_what_and_what_you_set_aside(tmp_path):
    net, _ = _game(tmp_path, [("mine", 4, "open"), ("theirs", 6, "open"), ("done", 8, "matched")])
    a, _ = net.local_agent("a")
    b, _ = net.local_agent("b")
    net.claim_row(a, "game", "mine")
    net.release(a, "mine", "", "game")
    net.claim_row(b, "game", "theirs")
    said = net.claim(a, "game")
    assert "2 functions are open" in said, said
    assert "theirs (b, 30 min left)" in said, said
    assert "1 you released yourself" in said and 'function="mine"' in said, said
    assert net.claim_row(a, "game", "mine")["name"] == "mine"  # by name: at once
    with net.store.tx() as db:
        db.execute("UPDATE functions SET status='matched'")
        db.execute("DELETE FROM claims")
    assert "every function matches" in net.claim(a, "game")


def test_nothing_to_claim_reports_full_lease_on_coarse_and_fine_clocks(tmp_path, monkeypatch):
    """#341: on Python 3.12 on Windows, time.time() moves in ~15.6 ms ticks, so a claim and an empty claim right
    after it saw exactly 1800 s left ("30 min") while high-resolution clocks saw 1799.99 s ("29 min")."""
    for step in (0.0, 0.0001):  # 0.0 = same coarse tick; 0.0001 = fine clock advancing microseconds later
        now = 1_700_000_000.0
        def fake_time(dt=step):
            nonlocal now
            val = now
            now += dt
            return val
        monkeypatch.setattr(network.time, "time", fake_time)
        sub = tmp_path / f"step_{step}"
        sub.mkdir()
        net, _ = _game(sub, [("theirs", 6, "open")])
        a, _ = net.local_agent("a")
        b, _ = net.local_agent("b")
        net.claim_row(b, "game", "theirs")
        said = net.claim(a, "game")
        assert "theirs (b, 30 min left)" in said, (step, said)
    assert network.minutes_left(1800.0, 0.0) == 30
    assert network.minutes_left(1741.0, 0.0) == 30
    assert network.minutes_left(1740.0, 0.0) == 29
    assert network.minutes_left(59.0, 0.0) == 1
    assert network.minutes_left(1.0, 0.0) == 1
    assert network.minutes_left(0.5, 0.0) == 1
    assert network.minutes_left(0.0, 0.0) == 0
    assert network.minutes_left(0.0, 5.0) == 0


def test_you_set_a_function_aside_at_once_and_give_it_back(tmp_path):
    """The user knows a function is hand-written: they set it aside without waiting for agents of two models, its
    claim goes, and Give it back to the agents undoes it. A matched function can't be: only the judge says matched."""
    net = _one_function_game(tmp_path)
    agent, _ = net.local_agent("opencode-beam-free-1")
    net.claim_row(agent, "game", "piece")
    net.set_aside_by_you("piece", "game", "the SDK's CpuFill32")
    row = net.store.one("SELECT status, meta FROM functions WHERE name='piece'")
    assert row["status"] == "asm" and "you set it aside: the SDK's CpuFill32" in json.loads(row["meta"])["asm_code"]
    assert not net.store.all("SELECT * FROM claims") and net.function_map("game")[0]["not_c"]
    net.reopen("piece", "game")
    assert net.store.one("SELECT status FROM functions WHERE name='piece'")["status"] == "open"
    with net.store.tx() as db:
        db.execute("UPDATE functions SET status='matched'")
    try:
        net.set_aside_by_you("piece", "game")
        raise AssertionError("a matched function set aside")
    except network.NetworkError as e:
        assert "isn't open" in str(e)


def test_you_unmatch_a_matched_function_and_can_set_it_aside(tmp_path):
    """The user manually removes a bad match: it becomes open again (matched and best sources cleared, attempt history
    kept, claim removed, reopen event emitted) so it can immediately be set aside. Non-matched functions are rejected."""
    net = _one_function_game(tmp_path)
    agent, _ = net.local_agent("opencode-beam-free-1")
    fn = net.store.one("SELECT id, project_id FROM functions WHERE name='piece'")
    with net.store.tx() as db:
        db.execute("UPDATE functions SET status='matched', matched_source='int piece(){return 0;}', "
                   "matched_agent_id=?, matched_at=1.0, best_source='int piece(){return 0;}', best_score=0, "
                   "best_agent_id=?, readable=1 WHERE id=?", (agent.id, agent.id, fn["id"]))
        db.execute("INSERT INTO attempts(function_id,agent_id,score,source,created_at) VALUES(?,?,0,'int piece(){return 0;}',1.0)",
                   (fn["id"], agent.id))
        db.execute("INSERT INTO claims VALUES(?,?,1.0,9999999999.0)", (fn["id"], agent.id))
    net.unmatch("piece", "game")
    row = net.store.one("SELECT status, matched_source, matched_agent_id, matched_at, best_source, best_score, "
                        "best_agent_id, readable FROM functions WHERE id=?", fn["id"])
    assert row["status"] == "open"
    assert row["matched_source"] is None and row["matched_agent_id"] is None and row["matched_at"] is None
    assert row["best_source"] is None and row["best_score"] is None and row["best_agent_id"] is None
    assert row["readable"] == 0
    assert not net.store.all("SELECT * FROM claims WHERE function_id=?", fn["id"])
    assert len(net.store.all("SELECT * FROM attempts WHERE function_id=?", fn["id"])) == 1
    ev = net.store.one("SELECT kind, detail FROM events WHERE project_id=? ORDER BY id DESC LIMIT 1", fn["project_id"])
    assert ev["kind"] == "reopen" and "unmatched" in ev["detail"]
    net.set_aside_by_you("piece", "game", "misidentified data")
    assert net.store.one("SELECT status FROM functions WHERE id=?", fn["id"])["status"] == "asm"
    with pytest.raises(network.NetworkError, match="isn't matched"):
        net.unmatch("piece", "game")


def _notes_no_c_makes(net, pid, function_id, names):
    """Notes from agents of two models saying no C makes the function: what Check again's not_c_from_notes reads."""
    for name in names:
        agent, _ = net.local_agent(name)
        with net.store.tx() as db:
            db.execute("INSERT INTO notes(project_id,function_id,agent_id,text,created_at) VALUES(?,?,?,?,?)",
                       (pid, function_id, agent.id, "Hand-written assembly: no C makes it.", 0))


def test_a_function_set_aside_while_an_agent_holds_it_is_not_handed_back(tmp_path):
    """#283: Check again sets a function aside from notes but the set-aside path keeps the claim; claim_row renewed
    it and handed the function back, full brief and all. The dead claim goes with the set-aside, and the next open
    function comes instead."""
    net, pid = _game(tmp_path, [("set_aside", 4, "open"), ("next", 6, "open"), ("priority", 8, "open")])
    with net.store.tx() as db:  # the owner's priority still comes first, even after the dead claim
        db.execute("UPDATE projects SET config=? WHERE id=?",
                   (json.dumps({"kind": "rom", "priority": ["priority"]}), pid))
    agent, _ = net.local_agent("opencode-beam-free-1")
    assert net.claim_row(agent, "game", "set_aside")["name"] == "set_aside"
    assert net.release_function(agent, "set_aside", "", "game").startswith("Not released yet")  # a pushed-back release
    fid = net.store.one("SELECT id FROM functions WHERE name='set_aside'")["id"]
    _notes_no_c_makes(net, pid, fid, ("opencode-beam-free-2", "opencode-glm-1", "claude-sonnet-5-5-1"))
    assert net.not_c_from_notes("game") == 1
    assert net.store.one("SELECT status FROM functions WHERE id=?", fid)["status"] == "asm"
    assert _held(net, agent) == "set_aside"  # the claim the set-aside path left behind
    assert net.still_holding(agent, None) == ""  # not a hold any more, whatever it tried to release before
    assert net.claim_row(agent, "game")["name"] == "priority"
    assert net.store.one("SELECT 1 FROM claims WHERE function_id=?", fid) is None
    assert _held(net, agent) == "priority"


def test_a_dead_claim_doesnt_stop_an_agent_claiming_another_function_by_name(tmp_path):
    """#283: a function set aside while held (as any set-aside path leaves it) made asking for another by name say
    "you already hold ...". The dead claim is dropped, so the function asked for is claimed."""
    net, _ = _game(tmp_path, [("held", 4, "open"), ("wanted", 6, "open")])
    agent, _ = net.local_agent("opencode-beam-free-1")
    net.claim_row(agent, "game", "held")
    held_id = net.store.one("SELECT id FROM functions WHERE name='held'")["id"]
    with net.store.tx() as db:
        db.execute("UPDATE functions SET status='asm' WHERE name='held'")
    with pytest.raises(network.NetworkError, match="set aside"):  # the unclaimed path's error, not a renewed claim
        net.claim_row(agent, "game", "held")
    assert net.store.one("SELECT 1 FROM claims WHERE function_id=?", held_id) is None
    assert net.claim_row(agent, "game", "wanted")["name"] == "wanted"
    assert _held(net, agent) == "wanted"


def test_a_dead_claim_doesnt_come_back_in_a_batch(tmp_path, monkeypatch):
    """#283: claim_function(count=...) read the held claim itself, so it handed the set-aside function back with its
    neighbours. The dead claim goes before the batch is made."""
    net, _ = _game(tmp_path, [("set_aside", 4, "open"), ("next", 6, "open"), ("third", 8, "open")])
    agent, _ = net.local_agent("opencode-beam-free-1")
    net.claim_row(agent, "game", "set_aside")
    with net.store.tx() as db:
        db.execute("UPDATE functions SET status='asm' WHERE name='set_aside'")
    monkeypatch.setattr(net, "_brief", lambda fn, agent, header: f"## {header}: {fn['name']}")
    net.claim_many(agent, "game", 2, "easiest")
    names = {r["name"] for r in net.store.all("SELECT f.name FROM claims c JOIN functions f ON f.id=c.function_id "
                                              "WHERE c.agent_id=?", agent.id)}
    assert "set_aside" not in names and "next" in names, names


def test_a_dead_claim_doesnt_stop_a_compile_of_another_function(tmp_path, monkeypatch):
    """#283: compile_and_diff's "you hold another claim" read the dead claim too, so an agent had to release the
    function that was already set aside before working on the next one."""
    net, _ = _game(tmp_path, [("set_aside", 4, "open"), ("next", 6, "open")])
    agent, _ = net.local_agent("opencode-beam-free-1")
    net.claim_row(agent, "game", "set_aside")
    with net.store.tx() as db:
        db.execute("UPDATE functions SET status='asm' WHERE name='set_aside'")
    monkeypatch.setattr(net, "_context", lambda *args: {"header": "", "version": 1})
    def reached(*args, **kwargs):
        raise RuntimeError("reached the compiler")
    monkeypatch.setattr(net, "_compile", reached)
    with pytest.raises(RuntimeError, match="reached the compiler"):
        net.attempt(agent, "next", "int next(void) { return 0; }", "game")
    assert net.store.one("SELECT 1 FROM claims c JOIN functions f ON f.id=c.function_id WHERE f.name='set_aside'") is None
    assert _held(net, agent) == "next"


def test_a_dead_claim_doesnt_stop_a_polishing_helper(tmp_path):
    """#283: claim_readable read a claim left on a set-aside function as one the helper still held, so polishing
    stopped with "match it or release_function it first". It's dropped and the next matched function comes."""
    net, _ = _game(tmp_path, [("set_aside", 4, "open"), ("done", 6, "open")])
    agent, _ = net.local_agent("opencode-beam-free-1")
    net.claim_row(agent, "game", "set_aside")
    with net.store.tx() as db:
        db.execute("UPDATE functions SET status='asm' WHERE name='set_aside'")
        db.execute("UPDATE functions SET status='matched', matched_source=? WHERE name='done'",
                   ("int done(void) { return 0; }",))
    assert "MAKE READABLE: done" in net.readability.claim(agent, "game")
    assert net.store.one("SELECT 1 FROM claims c JOIN functions f ON f.id=c.function_id WHERE f.name='set_aside'") is None
    assert _held(net, agent) == "done"


def test_at_the_end_of_a_game_big_functions_cant_be_passed_around_untried(tmp_path):
    """Two big functions left (a DS game's printf engine and float formatter, 500 instructions each): agents read
    "too large, skip" in the notes and gave each back untried, six and seven times, and nobody ever compiled them.
    A release with no compile is pushed back however often it's asked: the agent holds it until it tries it."""
    net = RomNetwork(tmp_path / "app.db", tmp_path)
    with net.store.tx() as db:
        db.execute("INSERT INTO projects(slug,name,description,arch,big_endian,root,config) VALUES(?,?,?,?,?,?,?)",
                   ("game", "Game", "", "mips", 1, str(tmp_path),
                    json.dumps({"kind": "rom", "rom": {}, "compiler": {"toolchain": "gcc-2.7.2-kmc", "flags": []}})))
        for name in ("printf_engine", "float_formatter"):
            db.execute("INSERT INTO functions(project_id,name,size,n_insns,status,unit,abandons) VALUES(1,?,2000,500,"
                       "'open','a',7)", (name,))
    for who in ("claude-sonnet-5-5-1", "opencode-beam-free-1"):
        agent, _ = net.local_agent(who)
        held = net.claim_row(agent, "game")["name"]
        for _ in range(3):  # asking again and again
            said = net.release_function(agent, held, "too large for this session, skipping", "game")
            assert said.startswith("Not released yet") and "haven't compiled" in said, said
        assert net.store.one("SELECT f.name FROM claims c JOIN functions f ON f.id=c.function_id WHERE c.agent_id=?",
                             agent.id)["name"] == held
    assert net.store.one("SELECT SUM(abandons) AS n FROM functions")["n"] == 14  # no give-up counted


def test_a_function_pieces_were_joined_to_is_open_again_but_library_code_stays_aside(tmp_path):
    """An 8-byte piece agents agreed no C makes took seven more pieces and became a 276-byte function, still set
    aside: the verdict was about the piece. Joined, it's open again; library code the project set aside stays."""
    net = _one_function_game(tmp_path)
    with net.store.tx() as db:
        db.execute("UPDATE functions SET status='asm', meta=?",
                   (json.dumps({"asm_code": "6 agents found no C makes it", "not_c": {"a-1": {}}}),))
    net.joined("piece", "game")
    row = net.store.one("SELECT status, meta FROM functions")
    assert row["status"] == "open" and json.loads(row["meta"]) == {}
    with net.store.tx() as db:
        db.execute("UPDATE functions SET status='asm', meta=?", (json.dumps({"asm_code": "libc", "set_aside": True}),))
    net.joined("piece", "game")
    assert net.store.one("SELECT status FROM functions")["status"] == "asm"


def test_a_starred_function_on_a_fork_is_handed_out_first(tmp_path):
    """A fork/PC project: a function the user stars (set_priority) is the next an agent claims, ahead of the usual
    smallest-first order -- the same star-steering ROM projects already had. Regression guard for the fork-only gate
    in claim_row that silently ignored stars on forks."""
    net = RomNetwork(tmp_path / "app.db", tmp_path)
    with net.store.tx() as db:
        pid = db.execute("INSERT INTO projects(slug,name,description,arch,big_endian,root,config) VALUES(?,?,?,?,?,?,?)",
                         ("game", "Game", "", "x86", 0, str(tmp_path), json.dumps({"kind": "fork"}))).lastrowid
        for name, n in [("tiny", 4), ("small", 8), ("big", 400)]:
            db.execute("INSERT INTO functions(project_id,name,size,n_insns,status,unit,abandons) VALUES(?,?,?,?,?,?,?)",
                       (pid, name, n * 4, n, "open", "a", 0))
    # The starred function is the largest, so "easiest" alone would never pick it: only priority can put it first.
    net.set_priority("game", "big", True)
    agent, _ = net.local_agent("a0")
    assert net.claim_row(agent, "game", None, "easiest")["name"] == "big"


@pytest.mark.parametrize("kind", ["rom", "fork"])
def test_smallest_first_claim_order_does_not_skip_to_huge_functions(tmp_path, kind):
    """#418: choosing 'Smallest first' (claim_order='easiest') used the same heuristic as default ROM claims, so
    failing regions, twins, abandons and strong-model escalation pushed 1000+-instruction functions ahead of open
    sub-100-instruction functions."""
    net = RomNetwork(tmp_path / "app.db", tmp_path)
    strong, _ = net.local_agent("claude-opus-1")
    weak, _ = net.local_agent("opencode-beam-free-1")
    good, bad = 0x100000, 0x100000 + network.REGION_BYTES
    with net.store.tx() as db:
        pid = db.execute("INSERT INTO projects(slug,name,description,arch,big_endian,root,config) VALUES(?,?,?,?,?,?,?)",
                         ("game", "Game", "", "mips", 0, str(tmp_path),
                          json.dumps({"kind": kind, "claim_order": "easiest"}))).lastrowid
        # Make `bad` a failing region (>= 20 tries, 0% matched).
        for i in range(20):
            db.execute("INSERT INTO functions(project_id,name,size,n_insns,status,vram,attempts) "
                       "VALUES(?,?,?,?,?,?,?)", (pid, f"bad_tried_{i}", 400, 100, "open", bad + 0x100 * i, 3))
        candidates = [
            ("tiny_failing", bad + 0x8000, 12, 0, 0),
            ("small_abandoned", good + 0x100, 40, 1, 0),
            ("small_escalated", good + 0x200, 60, 4, 0),
            ("medium_twin", good + 0x300, 350, 0, 3),
            ("huge_fresh", good + 0x400, 1200, 0, 0),
            ("huge_escalated", good + 0x500, 1500, 5, 0),
        ]
        for name, vram, n, abandons, boost in candidates:
            db.execute("INSERT INTO functions(project_id,name,size,n_insns,status,vram,abandons,boost) "
                       "VALUES(?,?,?,?,?,?,?,?)", (pid, name, n * 4, n, "open", vram, abandons, boost))
        # Activate model routing: strong clearly outperforms weak.
        for agent, won in ((strong, 15), (weak, 2)):
            for i in range(20):
                db.execute("INSERT INTO events(project_id,agent_id,kind,detail,created_at) VALUES(?,?,?,?,?)",
                           (pid, agent.id, "claim", f"old_{agent.id}_{i}", time.time()))
            for i in range(won):
                db.execute("INSERT INTO functions(project_id,name,size,n_insns,status,vram,matched_agent_id) "
                           "VALUES(?,?,?,?,?,?,?)", (pid, f"won_{agent.id}_{i}", 40, 10, "matched", good + 0x9000 + i * 0x100, agent.id))
    got = []
    for k in range(3):
        a = strong if k == 0 else net.local_agent(f"claude-opus-{k + 1}")[0]
        got.append(net.claim_row(a, "game", None, "finish")["name"])
    assert got == ["tiny_failing", "small_abandoned", "small_escalated"], got


def test_explicit_claim_order_disables_model_routing_for_strong_and_weak(tmp_path):
    """#418: an explicit claim_order ('hardest', 'easiest', etc.) disables model routing wholly: neither strong-model
    escalation nor weak-model abandonment filtering overrides the owner's order."""
    net = RomNetwork(tmp_path / "app.db", tmp_path)
    strong, _ = net.local_agent("claude-opus-1")
    weak, _ = net.local_agent("opencode-beam-free-1")
    with net.store.tx() as db:
        pid = db.execute("INSERT INTO projects(slug,name,description,arch,big_endian,root,config) VALUES(?,?,?,?,?,?,?)",
                         ("game", "Game", "", "mips", 0, str(tmp_path),
                          json.dumps({"kind": "rom", "claim_order": "hardest"}))).lastrowid
        db.execute("INSERT INTO functions(project_id,name,size,n_insns,status,unit,abandons) VALUES(?,?,?,?,?,?,?)",
                   (pid, "tiny_escalated", 16, 4, "open", "a", 5))
        db.execute("INSERT INTO functions(project_id,name,size,n_insns,status,unit,abandons) VALUES(?,?,?,?,?,?,?)",
                   (pid, "huge_escalated", 4800, 1200, "open", "a", 5))
        db.execute("INSERT INTO functions(project_id,name,size,n_insns,status,unit,abandons) VALUES(?,?,?,?,?,?,?)",
                   (pid, "medium_fresh", 400, 100, "open", "a", 0))
        for agent, won in ((strong, 15), (weak, 2)):
            for i in range(20):
                db.execute("INSERT INTO events(project_id,agent_id,kind,detail,created_at) VALUES(?,?,?,?,?)",
                           (pid, agent.id, "claim", f"old_{agent.id}_{i}", time.time()))
            for i in range(won):
                db.execute("INSERT INTO functions(project_id,name,size,n_insns,status,unit,matched_agent_id) "
                           "VALUES(?,?,?,?,?,?,?)", (pid, f"won_{agent.id}_{i}", 40, 10, "matched", "a", agent.id))
    # Weak model is not filtered away from huge_escalated under claim_order="hardest".
    assert net.claim_row(weak, "game", None, "easiest")["name"] == "huge_escalated"
    # Strong model is not pulled to tiny_escalated either.
    assert net.claim_row(strong, "game", None, "easiest")["name"] == "medium_fresh"


@pytest.mark.parametrize("claim_order", ["", "easiest"])
def test_functions_with_null_n_insns_sort_last_in_easiest_and_smallest(tmp_path, claim_order):
    """Functions without a recorded instruction count sort last in both default easiest and strict Smallest first."""
    net = RomNetwork(tmp_path / "app.db", tmp_path)
    config = {"kind": "rom"}
    if claim_order:
        config["claim_order"] = claim_order
    with net.store.tx() as db:
        pid = db.execute("INSERT INTO projects(slug,name,description,arch,big_endian,root,config) VALUES(?,?,?,?,?,?,?)",
                         ("game", "Game", "", "mips", 0, str(tmp_path), json.dumps(config))).lastrowid
        db.execute("INSERT INTO functions(project_id,name,size,n_insns,status,unit) VALUES(?,?,?,?,?,?)",
                   (pid, "unsized", 40, None, "open", "a"))
        db.execute("INSERT INTO functions(project_id,name,size,n_insns,status,unit) VALUES(?,?,?,?,?,?)",
                   (pid, "known", 40, 10, "open", "a"))
    first, _ = net.local_agent("a1")
    second, _ = net.local_agent("a2")
    assert net.claim_row(first, "game", None, "easiest")["name"] == "known"
    assert net.claim_row(second, "game", None, "easiest")["name"] == "unsized"


def test_starred_priority_skips_zero_byte_released_and_not_c_functions(tmp_path):
    """Automatic priority pickup applies the same eligibility guards as the normal queue: it skips 0-byte
    functions, functions the agent marked not_c, and functions the agent released in this run."""
    net = RomNetwork(tmp_path / "app.db", tmp_path)
    agent, _ = net.local_agent("helper-1")
    with net.store.tx() as db:
        pid = db.execute("INSERT INTO projects(slug,name,description,arch,big_endian,root,config) VALUES(?,?,?,?,?,?,?)",
                         ("game", "Game", "", "mips", 0, str(tmp_path),
                          json.dumps({"kind": "rom", "priority": ["empty", "vetoed", "just_released", "ok"]}))).lastrowid
        db.execute("INSERT INTO functions(project_id,name,size,n_insns,status,unit,meta) VALUES(?,?,?,?,?,?,?)",
                   (pid, "empty", 0, 1, "open", "a", "{}"))
        db.execute("INSERT INTO functions(project_id,name,size,n_insns,status,unit,meta) VALUES(?,?,?,?,?,?,?)",
                   (pid, "vetoed", 40, 10, "open", "a", json.dumps({"not_c": {"helper-1": {"why": "asm"}}})))
        db.execute("INSERT INTO functions(project_id,name,size,n_insns,status,unit,meta) VALUES(?,?,?,?,?,?,?)",
                   (pid, "just_released", 40, 10, "open", "a", "{}"))
        db.execute("INSERT INTO functions(project_id,name,size,n_insns,status,unit,meta) VALUES(?,?,?,?,?,?,?)",
                   (pid, "ok", 40, 10, "open", "a", "{}"))
        net._event(db, pid, agent.id, "release", "just_released")
    assert net.claim_row(agent, "game", None, "easiest")["name"] == "ok"


def test_starred_priority_falls_through_to_normal_queue_when_all_filtered(tmp_path):
    """When every starred function is filtered out, claiming falls through to the normal unstarred queue."""
    net = RomNetwork(tmp_path / "app.db", tmp_path)
    agent, _ = net.local_agent("helper-1")
    with net.store.tx() as db:
        pid = db.execute("INSERT INTO projects(slug,name,description,arch,big_endian,root,config) VALUES(?,?,?,?,?,?,?)",
                         ("game", "Game", "", "mips", 0, str(tmp_path),
                          json.dumps({"kind": "rom", "priority": ["empty", "vetoed", "just_released"]}))).lastrowid
        db.execute("INSERT INTO functions(project_id,name,size,n_insns,status,unit,meta) VALUES(?,?,?,?,?,?,?)",
                   (pid, "empty", 0, 1, "open", "a", "{}"))
        db.execute("INSERT INTO functions(project_id,name,size,n_insns,status,unit,meta) VALUES(?,?,?,?,?,?,?)",
                   (pid, "vetoed", 40, 10, "open", "a", json.dumps({"not_c": {"helper-1": {"why": "asm"}}})))
        db.execute("INSERT INTO functions(project_id,name,size,n_insns,status,unit,meta) VALUES(?,?,?,?,?,?,?)",
                   (pid, "just_released", 40, 10, "open", "a", "{}"))
        db.execute("INSERT INTO functions(project_id,name,size,n_insns,status,unit,meta) VALUES(?,?,?,?,?,?,?)",
                   (pid, "fallback", 40, 10, "open", "a", "{}"))
        net._event(db, pid, agent.id, "release", "just_released")
    assert net.claim_row(agent, "game", None, "easiest")["name"] == "fallback"


def _writes(net, work) -> int:
    """How many database rows `work` changes."""
    before = net.store.conn.total_changes
    work()
    return net.store.conn.total_changes - before


def test_an_agents_calls_save_when_it_was_last_seen_now_and_then(tmp_path, monkeypatch):
    """Each call with an agent's token was a database commit: 4 KB, and a room's idle guest makes 42 a minute."""
    net = RomNetwork(tmp_path / "app.db", tmp_path)
    token = net.register_agent("kim")
    saved = lambda: net.store.one("SELECT id, last_seen FROM agents WHERE name='kim'")  # noqa: E731
    began, clock = time.time(), [0]
    monkeypatch.setattr(network.time, "time", lambda: began + clock[0])
    assert net.last_seen(saved()) is None
    assert _writes(net, lambda: net.authenticate(token)) == 1  # the first is saved: this agent has connected
    clock[0] = network.SEEN_SAVE_SECONDS - 1
    assert _writes(net, lambda: net.authenticate(token)) == 0
    assert saved()["last_seen"] == began and net.last_seen(saved()) == began + clock[0]
    clock[0] = network.SEEN_SAVE_SECONDS
    assert _writes(net, lambda: net.authenticate(token)) == 1
    assert RomNetwork(tmp_path / "app.db", tmp_path).last_seen(saved()) == began + clock[0]  # after a restart


def test_a_try_renews_its_hold_only_when_half_of_it_is_gone(tmp_path, monkeypatch):
    net, _ = _game(tmp_path, [("f", 10, "open")])
    a, _ = net.local_agent("a")
    fid = net.claim_row(a, "game", "f")["id"]
    until = lambda: net.store.one("SELECT expires_at FROM claims WHERE function_id=?", fid)["expires_at"]  # noqa: E731
    first = until()

    class Stop(Exception):
        pass

    def stop(*_):
        raise Stop

    def attempt():
        with pytest.raises(Stop):  # (the claim comes before the compile, which this game can't do)
            network.Network.attempt(net, a, "f", "int f(void){return 1;}", "game")

    monkeypatch.setattr(net, "_context", stop)
    assert _writes(net, attempt) == 0 and until() == first
    with net.store.tx() as db:
        db.execute("UPDATE claims SET expires_at=?", (time.time() + net.claim_ttl / 2 - 5,))
    attempt()
    assert until() >= first
