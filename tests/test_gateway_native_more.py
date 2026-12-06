"""search_notes, resolve_addresses and get_function's draft and matched sections answered by the MCP gateway itself
(gateway/src/native/more.rs), byte for byte as the app's endpoint answers them, and left to the app wherever the
app's own lookup, repr or paging decides the answer."""
import json
import struct
import time

import pytest

from decompnet.app import mcp_gateway
from tests.test_gateway_native import call, setup  # noqa: F401  (the fixture)

pytestmark = pytest.mark.skipif(mcp_gateway.built() is None,
                                reason="the gateway isn't built (cargo build --release in gateway/)")

LONG_SEED = "int f(void) {\n" + "    /* café, draft */ return 1;\n" * 40 + "}\n"  # past the compressed-storage threshold


@pytest.fixture
def world(setup):  # noqa: F811
    net = setup.net
    other, _ = net.local_agent("note-writer")
    old = time.time() - 40000  # (hours old: the same text a second apart)
    with net.store.tx() as db:
        pid = db.execute("SELECT id FROM projects WHERE slug='game'").fetchone()[0]
        fid = db.execute("SELECT id FROM functions WHERE name='f'").fetchone()[0]
        for name, vram, size, unit, offset in (("g", 0x80001000, 16, "other.c", 0x2000),
                                               ("h", 0x80003000, 32, "src/café.c", 0x4000),
                                               ("far", 0x80005000, 4, "src/café.c", None)):
            db.execute("INSERT INTO functions(project_id,name,size,n_insns,status,vram,unit,rom_offset,asm) "
                       "VALUES(?,?,?,?,?,?,?,?,'')", (pid, name, size, size // 4, "open", vram, unit, offset))
        db.execute("UPDATE functions SET size=16, rom_offset=0x1000 WHERE name='f'")
        db.execute("INSERT INTO functions(project_id,name,size,n_insns,status,vram,unit,asm) "
                   "VALUES(?,'k',8,2,'open',0x80008000,'src/café.c','')", (pid,))
        kid = db.execute("SELECT id FROM functions WHERE name='k'").fetchone()[0]
        faid = db.execute("SELECT id FROM functions WHERE name='far'").fetchone()[0]
        hid2 = db.execute("SELECT id FROM functions WHERE name='h'").fetchone()[0]
        db.executemany("INSERT INTO settings VALUES(?,?)", [(f"permuter-checkpoint:{kid}", "[]"),
                                                            (f"candidate-quality:{faid}", "[]"),
                                                            (f"agent-experiment:{faid}", "{}")])
        db.execute("INSERT INTO notes(project_id,function_id,agent_id,text,created_at) VALUES(?,?,NULL,?,0)",
                   (pid, hid2, "Wrong code in the loop"))
        db.execute("INSERT INTO functions(project_id,name,size,n_insns,status,vram,unit,best_score,asm) "
                   "VALUES(?,'m',8,2,'matched',0x80007000,'src/café.c',0,'')", (pid,))
        db.execute("UPDATE functions SET meta=? WHERE name='h'",
                   ('{"symbol": "alias_sym", "demangled": "int __cdecl Klass::method_x(void)"}',))
        db.executemany("INSERT INTO symbols(project_id,name,address,size,kind) VALUES(?,?,?,?,?)",
                       [(pid, "helper", 0x80003000, 32, "func"), (pid, "gTable", 0x80002000, 16, "data"),
                        (pid, "gBlob", 0x80006000, 8, "data"), (pid, "gOverlap", 0x80001004, 4, "data")])
        db.executemany("INSERT INTO notes(project_id,function_id,agent_id,text,created_at) VALUES(?,?,?,?,?)",
                       [(pid, fid, setup.agent.id, "first note about f", old),
                        (pid, None, other.id, "A project note: 100% sure_thing", old + 30),
                        (pid, fid, 99999, "an orphan's note, café ☕", old + 60),
                        (pid, None, None, "an anonymous note", 0),
                        (pid, fid, setup.agent.id, "very recent note", time.time() - 3000)])
        gid = db.execute("SELECT id FROM functions WHERE name='g'").fetchone()[0]
        hid = db.execute("SELECT id FROM functions WHERE name='h'").fetchone()[0]
        for agent_id, score, digest, hint in ((setup.agent.id, 5, "abcdef0123456789abcdef", "stack frame differs"),
                                              (setup.agent.id, None, None, None), (other.id, 3, "abcdef0123456789zzzz", None),
                                              (other.id, 0, "0011223344556677", "matched ☕"), (None, 7, "", None)):
            attempt = db.execute("INSERT INTO attempts(function_id,agent_id,score,compiled,source,created_at,source_digest) "
                                 "VALUES(?,?,?,1,'int f(){}',?,?)", (fid, agent_id, score, old, digest)).lastrowid
            if hint:
                db.execute("INSERT INTO attempt_hints VALUES(?,?,?)", (attempt, fid, hint))
        db.executemany("INSERT INTO agent_variant_runs(function_id,family,revision,trials,best_score,created_at) "
                       "VALUES(?,?,?,?,?,?)", [(fid, "casts", "r1", 6, 4, old), (fid, "signedness", "r1", 2, None, old),
                                               (fid, "casts", "r2", 5, 3, old), (gid, "casts", "r1", 1, 9, old)])
        db.executemany("INSERT INTO reuse_trials(function_id,signature,outcome,reason) VALUES(?,?,?,?)", [(fid, "a", "tried", "x"), (fid, "b", "tried", "y")])
        for i in range(30):  # (a long history of one: its text is past a page)
            db.execute("INSERT INTO attempts(function_id,agent_id,score,compiled,source,created_at,source_digest) "
                       "VALUES(?,?,?,1,'x',?,?)", (hid, other.id, i, old, f"{i:02d}" + "ab" * 8))
        db.execute("UPDATE functions SET seed=?, matched_source=NULL WHERE name='f'", (LONG_SEED,))
        db.execute("UPDATE functions SET seed='', matched_source=? WHERE name='g'", ("int g(void) {\n    return 2;\n}\n",))
        db.execute("UPDATE functions SET matched_source=? WHERE name='h'", ("x" * 40000,))
        db.execute("UPDATE functions SET matched_source=? WHERE name='far'", ("y" * 45000,))
    setup.gateway.changed()
    time.sleep(0.3)
    return setup


NOTES = [{"query": q} for q in ("note", "NOTE", "f", "%", "_", "sure_thing", "café", "☕", "zzz-nothing", "it's nothing",
                                "say \"no\" to 'x'", "back\\slash", "")]
ADDRESSES = [["f"], ["g"], ["f", "h", "far"], ["0x80001000"], ["0x80001004"], ["0x80001008"], ["0x80001010"],
             ["func_80001000"], ["D_80002004"], ["0x80002008"], ["gTable"], ["gTable+4"], ["gTable+0x8"], ["gTable+16"],
             ["helper"], ["helper+4"], ["h+4"], ["f+4"], ["0x90000000"], ["0X80003004"], ["`f`"], ["  f  "],
             ["gBlob", "gOverlap", "nothing+4"], ["nosuch_name"], ["x"], ["func_8000100"], ["0x80007000+0"], ["0x80001000+0x80000000"]]
BEYOND_64_BITS = [["0xFFFFFFFFFFFFFFFFFF"], ["x+99999999999999999999"]]
# (a page of a long text: read from an offset, over what one page holds, with a small or a huge limit)
FUNCTIONS = [{"function": "f", "section": "history", "start": 10}, {"function": "f", "section": "history", "limit": 200},
             {"function": "f", "section": "history", "limit": 100}, {"function": "f", "section": "history", "start": 400, "limit": 300},
             {"function": "f", "section": "history", "start": 99999}, {"function": "h", "section": "history", "start": 1000},
             {"function": "g", "section": "matched", "start": 3}, {"function": "g", "section": "matched", "start": 3, "limit": 5},
             {"function": "far", "section": "matched"}, {"function": "far", "section": "matched", "start": 30000, "limit": 12000},
             {"function": "far", "section": "matched", "start": 44990, "limit": 99999},
             {"function": "h", "section": "matched"}, {"function": "h", "section": "matched", "start": -5},
             {"function": "g", "section": "quality", "start": 1}, {"function": "g", "section": "experiment", "start": 2},
             {"function": "g", "section": "quality", "start": 1, "limit": 50},
             {"function": "f", "section": "draft"}, {"function": "g", "section": "draft"},
             {"function": "g", "section": "matched"}, {"function": "f", "section": "matched"},
             {"function": "g", "section": "matched", "start": 0, "limit": 100},
             {"function": "g", "section": "draft", "start": 5},
             {"function": "f", "section": "history"}, {"function": "g", "section": "history"},
             {"function": "g", "section": "quality"}, {"function": "m", "section": "quality"},
             {"function": "g", "section": "experiment"}, {"function": "k", "section": "experiment"},
             {"function": "g", "section": "quality", "limit": 12000},
             {"function": "m", "section": "summary"}, {"function": "m"}, {"function": "m", "section": "summary", "start": 4},
             {"function": "h", "section": "history"}, {"function": "far", "section": "history"},
             {"function": "f", "section": "history", "limit": 5000},
             {"function": "f", "section": "history", "start": -3}]
# (a matched C of 40,000 characters is over what one page holds once fenced: the app pages it)
# What the app answers itself: a name or section it resolves or pages, arguments of another kind, errors.
LEFT = [("search_notes", {"query": "a'b\"c"}),
        ("search_notes", {"query": "x", "project": "game"}),
        ("resolve_addresses", {"queries": ["alias_sym"]}), ("resolve_addresses", {"queries": ["method_x"]}),
        ("resolve_addresses", {"queries": ["gTable", "Klass::go"]}), ("resolve_addresses", {"queries": ["CAFÉ"]}),
        ("resolve_addresses", {"queries": ["f"], "context_function": "g"}),
        ("resolve_addresses", {"queries": []}), ("resolve_addresses", {"queries": ["f"] * 21}),
        ("resolve_addresses", {"queries": ["   "]}), ("resolve_addresses", {"queries": ["a" * 201]}),
                ("resolve_addresses", {"queries": ["f\n"]}),
        ("get_function", {"function": "f"}), ("get_function", {"function": "f", "section": "summary"}),
        ("get_function", {"function": "f", "section": "quality"}), ("get_function", {"function": "h", "section": "quality"}),
        ("get_function", {"function": "k", "section": "quality"}), ("get_function", {"function": "far", "section": "quality"}),
        ("get_function", {"function": "far", "section": "experiment"}),
        ("get_function", {"function": "0x80001000", "section": "draft"}),
        ("get_function", {"function": "nothing", "section": "draft"})]


# Arguments the app's own schema refuses before any tool runs: its error, passed through unchanged.
INVALID = [("search_notes", {"query": 5}), ("search_notes", {}), ("resolve_addresses", {"queries": "f"}),
           ("resolve_addresses", {"queries": ["f", 3]}), ("get_function", {"function": "f", "section": "draft", "start": "x"}),
           ("get_function", {"function": "f", "section": "draft", "limit": 2.5})]


def answers(world, name, arguments):
    from_app = call(world.app, world.token, name, arguments)
    world.reached.clear()
    from_gateway = call(world.gateway.url, world.token, name, arguments)
    assert from_gateway == from_app
    return from_app


@pytest.mark.parametrize("arguments", NOTES)
def test_search_notes_as_the_app_answers(world, arguments):
    from_app = answers(world, "search_notes", arguments)
    if arguments["query"] in ("say \"no\" to 'x'", "back\\slash"):
        assert world.reached == ["search_notes"]  # (a repr the gateway doesn't reproduce)
    else:
        assert not from_app["result"].get("isError"), from_app
        assert world.reached == []


@pytest.mark.parametrize("queries", ADDRESSES)
def test_resolve_addresses_as_the_app_answers(world, queries):
    from_app = answers(world, "resolve_addresses", {"queries": queries})
    if queries == ["gBlob", "gOverlap", "nothing+4"] or queries == ["f", "h", "far"]:
        assert not from_app["result"].get("isError"), from_app
    assert world.reached == [], queries


@pytest.mark.parametrize("queries", BEYOND_64_BITS)
def test_an_address_beyond_64_bits_is_the_apps(world, queries):
    answers(world, "resolve_addresses", {"queries": queries})
    assert world.reached == ["resolve_addresses"]


@pytest.mark.parametrize("arguments", FUNCTIONS)
def test_get_function_sections_as_the_app_answers(world, arguments):
    from_app = answers(world, "get_function", arguments)
    assert not from_app["result"].get("isError"), from_app
    assert world.reached == []


@pytest.mark.parametrize("name,arguments", LEFT)
def test_what_the_app_decides_stays_with_the_app(world, name, arguments):
    answers(world, name, arguments)
    assert world.reached == [name]


@pytest.mark.parametrize("name,arguments", INVALID)
def test_refused_arguments_get_the_apps_error(world, name, arguments):
    from_app = answers(world, name, arguments)
    assert "error" in from_app or from_app["result"].get("isError")


def test_notes_are_read_fresh_and_ownership_follows_the_database(world):
    s = world
    before = call(s.gateway.url, s.token, "search_notes", {"query": "fresh"})["result"]["content"][0]["text"]
    assert before.startswith("No notes matching")
    with s.net.store.tx() as db:
        pid = db.execute("SELECT id FROM projects WHERE slug='game'").fetchone()[0]
        db.execute("INSERT INTO notes(project_id,function_id,agent_id,text,created_at) VALUES(?,?,?,?,?)",
                   (pid, None, s.agent.id, "fresh evidence", time.time() - 90000))
        db.execute("UPDATE functions SET vram=0x80009000 WHERE name='far'")
    answers(world, "search_notes", {"query": "fresh"})
    answers(world, "resolve_addresses", {"queries": ["0x80009000", "far"]})
    assert world.reached == []


@pytest.fixture
def image(world, tmp_path):
    """The ROM project's original image on disk, one split segment of it, and the console's RAM."""
    words = [0x80001010, 0x80003004, 0x3FC00000, 0x3DCCCCCD, 0x7FC00000, 0x501502F9, 0x00000000, 0x80002000,  # f32 1.5, 0.1, nan, 1e10
             0xDEADBEEF, 0x80900000, 0x41200000, 0x0000FFFF]
    rom = bytearray(0x20) + struct.pack(">12I", *words) + b"Hello, world\x00\x01\xff text tail" + bytes(range(64, 200))
    (tmp_path / "game.z64").write_bytes(bytes(rom))
    with world.net.store.tx() as db:
        db.execute("UPDATE projects SET root=?, config=json_set(config,'$.platform','n64','$.rom',json(?),'$.segments',json(?),"
                   "'$.big_endian',json('true'))",
                   (str(tmp_path), json.dumps({"file": "game.z64", "title": "G", "sha1": "", "size": len(rom),
                                               "game_code": "NGME", "region": "Europe"}),
                    json.dumps([{"name": "main", "rom_start": 0x20, "rom_end": len(rom), "vram": 0x80001000}])))
    world.gateway.changed()
    time.sleep(0.4)
    return world


READS = [{"what": "0x80001000"}, {"what": "80001000"}, {"what": "0x80001004", "length": 16}, {"what": "0x80001000", "length": 1000},
         {"what": "0x80001000", "length": 2}, {"what": " 0x80001010 "}, {"what": "func_80001000"}, {"what": "D_80001010", "length": 30},
         {"what": "gOverlap"}, {"what": "0x80001000", "length": 48}, {"what": "0x80001000", "length": 0}, {"what": "0x80001060", "length": 8},
         # outside the split segments: the engine's loaded images or unbacked memory, which the app reads
         {"what": "gTable"}, {"what": "helper", "length": 100}, {"what": "D_80002000"}, {"what": "0x800010A0", "length": 256},
         {"what": "func_80001000", "length": 300}]
OUTSIDE = ("gTable", "helper", "D_80002000", "0x800010A0")


@pytest.mark.parametrize("arguments", READS)
def test_read_data_as_the_app_answers(image, arguments):
    answers_ = answers(image, "read_data", arguments)
    assert not answers_["result"].get("isError"), answers_
    left = arguments["what"] in OUTSIDE or arguments.get("length", 0) in (300, 1000)
    assert image.reached == (["read_data"] if left else []), arguments


@pytest.mark.parametrize("arguments", [{"what": "0x10"}, {"what": "nosuch"}, {"what": "0x90000000"}, {"what": 5},
                                       {"what": "0x80001000", "length": "8"}, {"what": "café"}, {"what": "0x80001000", "length": 8.5},
                                       {"what": "0x80001000", "extra": 1}, {"what": ""}])
def test_read_data_left_to_the_app(image, arguments):
    answers(image, "read_data", arguments)
