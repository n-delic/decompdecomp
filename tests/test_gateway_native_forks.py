"""Fork (project mode) projects' tools answered by the MCP gateway itself (gateway/src/native.rs, native/fork.rs),
byte for byte as the app's endpoint answers them: read_file and search_code read the project's folder, list_functions
has the fork's own form, and the tools that read the database alone (get_claims, project_info, search_notes, guide,
get_function's database sections, add_note) answer for forks as for ROM projects. What a fork's build tree or the engine's memory
decides (get_assembly, read_data, resolve_addresses, the brief, file_status, standins_for) stays with the app."""
import json
import os
import time
from types import SimpleNamespace

import pytest

from decompnet.app import mcp_gateway, tool_reader
from tests.test_gateway_native import call, setup  # noqa: F401  (the fixture)

pytestmark = pytest.mark.skipif(mcp_gateway.built() is None,
                                reason="the gateway isn't built (cargo build --release in gateway/)")

LONG = "int long_line = " + " + ".join(str(n) for n in range(80)) + ";"
FILES = {
    "src/a.c": "#include \"x.h\"\nint alpha(int v) {\n\treturn v + 1;\n}\r\nint beta(void) { return 0; }\n\n// struct Foo {\n",
    "src/sub/b.cpp": "namespace n {\nint gamma() { return 2; }\n}\n" + LONG + "\n",
    "src/sub/deep/c.cc": "int delta;\nint func(int x);  // call func(1)\n",
    "src/café.c": "int café = 1; // naïve\nint plain = 2;\n",
    "src/notes.txt": "not code: alpha\n",
    "include/x.h": "#ifndef X_H\n#define X_H\nstruct Foo {\n    int a;\n};\n#endif\n",
    "include/y.hpp": "template <int N> struct Y { int v[N]; };\n",
    "tools/gen.inc": "alpha_table: .word 1\n",
    "build/gen.c": "int alpha_generated;\n",
    ".git/HEAD": "ref: refs/heads/main\n",
    "src/empty.c": "",
    "README.md": "# fork\n",
}


@pytest.fixture
def forked(setup, tmp_path):  # noqa: F811
    s = setup
    repo = tmp_path / "forkrepo"
    for name, content in FILES.items():
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content.encode())
    (repo / "src" / "blob.c").write_bytes(b"int x;\0\0\0")
    (repo / "orig").mkdir()
    (repo / "orig" / "baserom.bin").write_bytes(b"\0" * 8)
    (repo / "zz-big").mkdir()
    for k in range(5):
        (repo / "zz-big" / f"f{k}.c").write_text(f"int needle{k}; // needle\n" * 40)
    with s.net.store.tx() as db:
        pid = db.execute("SELECT id FROM projects WHERE slug='game'").fetchone()[0]
        db.execute("UPDATE projects SET root=?, config=json_set(config,'$.kind','fork','$.platform','n64')", (str(repo),))
        for name, unit, n, status, best in (("g1", "src/a.c", 12, "open", 40), ("g2", "src/a.c", 12, "open", None),
                                            ("g3", "src/sub/b.cpp", 3, "matched", 0), ("g4", "src/sub/b.cpp", 7, "open", 12.5),
                                            ("g5", "src/café.c", 30, "open", 5), ("x" * 45, "u" * 40, 1, "open", None)):
            db.execute("INSERT INTO functions(project_id,name,size,n_insns,status,unit,best_score) VALUES(?,?,?,?,?,?,?)",
                       (pid, name, n * 4, n, status, unit, best))
    s.net.__dict__.pop("_fork_slugs", None)
    s.repo = repo
    route(s)
    return s


def route(s, **changes):
    routes = tool_reader.routes(s.net, SimpleNamespace(assignments={s.agent.id: "game"}), SimpleNamespace(data={}))
    for key, value in changes.items():
        routes["projects"]["game"][key] = value
    s.state["routes"] = lambda: routes
    s.gateway.changed()
    time.sleep(0.3)
    return routes


def same(s, name, arguments, native=True):
    """The app's reply, then the gateway's: equal, and (native) without the app's help."""
    from_app = call(s.app, s.token, name, arguments)
    s.reached.clear()
    from_gateway = call(s.gateway.url, s.token, name, arguments)
    assert from_gateway == from_app, (name, arguments)
    assert (s.reached == []) == native, (name, arguments, s.reached)
    return from_app


def text_of(reply):
    return reply["result"]["content"][0]["text"]


READ = [
    {"path": "src/a.c"}, {"path": "src/a.c", "start": 3, "count": 2}, {"path": "src/a.c", "start": 0, "count": 0},
    {"path": "src/a.c", "start": -4}, {"path": "src/a.c", "start": 99}, {"path": "src/a.c", "count": 5000},
    {"path": "./src/a.c"}, {"path": "src//sub/b.cpp"}, {"file_path": "src/a.c", "offset": 2, "limit": 3},
    {"path": "src/a.c", "file_path": "src/sub/b.cpp", "offset": 0, "limit": 0}, {"path": "src/sub/b.cpp"},
    {"path": "src/empty.c"}, {"path": "include/x.h", "start": 2, "count": 3},
    {"path": "tools/gen.inc"}, {"path": "README.md"}, {"path": "include"}, {"path": "include/"}, {"path": "."}, {"path": "/"},
    {"path": "src/sub"}, {"path": "src/sub/deep"},
]
READ_LEFT = [
    {"path": "src/blob.c"}, {"path": "nope.c"}, {"path": "../x"}, {"path": "src/../../x"}, {"path": "/etc/passwd"},
    {"path": ".git/HEAD"}, {"path": ".git"}, {"path": "src/a.c", "start": "2"}, {"path": "src/a.c", "start": 1.5},
    {"path": "src/a.c", "start": True}, {"path": "src/a.c", "bogus": 1}, {}, {"path": ""}, {"path": "src/ä.c"}, {"path": "src"}, {"path": " include "}, {"path": "src/café.c"},
    {"path": "orig/baserom.bin"}, {"path": 7}, {"path": "src/a.c", "count": None},
]


@pytest.mark.parametrize("arguments", READ, ids=[json.dumps(a) for a in READ])
def test_read_file_is_the_apps(forked, arguments):
    reply = same(forked, "read_file", arguments)
    assert not reply["result"].get("isError"), reply


@pytest.mark.parametrize("arguments", READ_LEFT, ids=[json.dumps(a) for a in READ_LEFT])
def test_read_file_leaves_what_it_cannot_match_to_the_app(forked, arguments):
    from_app = call(forked.app, forked.token, "read_file", arguments)
    forked.reached.clear()
    assert call(forked.gateway.url, forked.token, "read_file", arguments) == from_app
    # (the app's own answer: a refusal, or an error before its handler runs)
    assert forked.reached == ["read_file"] or from_app["result"].get("isError")


def test_read_file_lists_a_folder_as_the_app_does(forked):
    text = text_of(same(forked, "read_file", {"path": "."}))
    assert text.startswith(". is a folder (")
    assert "build" not in text and ".git" not in text and "orig" not in text  # (kept out of the listing)
    for k in range(310):  # more than the 300 it lists
        (forked.repo / "zz-big" / f"extra{k:03d}.txt").write_text("x")
    same(forked, "read_file", {"path": "zz-big"})


def test_read_file_reads_a_file_through_a_link_as_the_app_does(forked):
    os.symlink(forked.repo / "src" / "a.c", forked.repo / "src" / "link.c")
    os.symlink(forked.repo / "build", forked.repo / "viabuild")
    os.symlink(forked.repo / ".git", forked.repo / "viagit")
    for path in ("src/link.c", "viabuild/gen.c", "viagit/HEAD", "src"):
        assert call(forked.gateway.url, forked.token, "read_file", {"path": path}) == call(
            forked.app, forked.token, "read_file", {"path": path}), path


SEARCH = [
    {"pattern": "alpha"}, {"pattern": "alpha", "glob": "src/**/*.c"}, {"pattern": "int \\w+\\("}, {"pattern": "^int\\s+[a-z]+;"},
    {"pattern": "func("}, {"pattern": "struct Foo {"}, {"pattern": "Foo|Y\\b"}, {"pattern": "needle"}, {"pattern": "zzz-none"},
    {"pattern": "return", "glob": "src/*.c"}, {"pattern": "return", "glob": "src/**.cpp"}, {"pattern": "int", "glob": "include/*.h"},
    {"pattern": "table", "glob": "tools/*.inc"}, {"pattern": "alpha", "glob": "*.md"}, {"pattern": "fork", "glob": "README.md"},
    {"pattern": "x", "glob": "src/sub/**/*.cc"}, {"pattern": "[a-c]{2}"}, {"pattern": "[^a-z ]+;"}, {"pattern": "a.b"},
    {"pattern": "naïve"}, {"pattern": "int"}, {"pattern": "long_line = 0"}, {"pattern": ""}, {"pattern": "\\{"},
    {"pattern": "(alpha|beta)\\("}, {"pattern": "int (\\w+)"}, {"pattern": "}"}, {"pattern": "[]x]"}, {"pattern": "a{2"},
    {"pattern": "needle", "glob": "zz-big/f?.c"}, {"pattern": "needle1", "glob": "zz-big/*"},
]
SEARCH_LEFT = [
    {"pattern": "(?i)ALPHA"}, {"pattern": "*alpha"}, {"pattern": "a**"}, {"pattern": "\\1"}, {"pattern": "alpha", "glob": "src/[ab].c"},
    {"pattern": "alpha", "glob": "../src/*.c"}, {"pattern": "alpha", "glob": "src/**/"}, {"pattern": "alpha", "glob": "**"},
    {"pattern": "\\w", "glob": "src/café.c"}, {"pattern": "\\s"}, {"pattern": "alpha", "extra": 1}, {"pattern": 5}, {},
    {"pattern": "alpha", "glob": "nowhere/*.c"},
]


@pytest.mark.parametrize("arguments", SEARCH, ids=[json.dumps(a) for a in SEARCH])
def test_search_code_is_the_apps(forked, arguments):
    # (a Unicode-aware class meeting a line with non-ASCII text, here src/café.c, is left to Python's own rules)
    unsure = any(mark in arguments["pattern"] for mark in ("\\w", "\\s", "\\b", "\\d")) and "glob" not in arguments
    same(forked, "search_code", arguments, native=not unsure)


@pytest.mark.parametrize("arguments", SEARCH_LEFT, ids=[json.dumps(a) for a in SEARCH_LEFT])
def test_search_code_leaves_what_it_cannot_match_to_the_app(forked, arguments):
    from_app = call(forked.app, forked.token, "search_code", arguments)
    forked.reached.clear()
    assert call(forked.gateway.url, forked.token, "search_code", arguments) == from_app


def test_search_code_stops_at_eighty_hits_and_skips_build_and_git(forked):
    text = text_of(same(forked, "search_code", {"pattern": "needle"}))
    assert text.endswith("... (more matches; narrow the pattern)") and text.count("\n") == 80
    assert "build/" not in text_of(same(forked, "search_code", {"pattern": "alpha"}))
    # a link to a file elsewhere in the project shows its file once more, under its own name
    os.symlink(forked.repo / "src" / "a.c", forked.repo / "src" / "link.c")
    from_gateway = call(forked.gateway.url, forked.token, "search_code", {"pattern": "alpha"})
    assert from_gateway == call(forked.app, forked.token, "search_code", {"pattern": "alpha"})


def test_search_code_with_a_file_that_is_not_utf8_goes_to_the_app(forked):
    (forked.repo / "src" / "latin.c").write_bytes(b"int caf\xe9 = alpha;\n")
    same(forked, "search_code", {"pattern": "alpha"}, native=False)


LIST = [{}, {"status": "all"}, {"status": "matched"}, {"status": "all", "limit": 2}, {"limit": 0}, {"limit": 1000},
        {"status": "open", "limit": 3}]


@pytest.mark.parametrize("arguments", LIST, ids=[json.dumps(a) for a in LIST])
def test_list_functions_has_the_forks_form(forked, arguments):
    reply = same(forked, "list_functions", arguments)
    assert "insns" in text_of(reply) or text_of(reply) == "none"


def test_list_functions_leaves_a_bad_status_to_the_app(forked):
    same(forked, "list_functions", {"status": "closed"}, native=False)
    same(forked, "list_functions", {"limit": "5"}, native=False)
    with forked.net.store.tx() as db:
        db.execute("DELETE FROM functions")
    same(forked, "list_functions", {"status": "all"})


DATABASE = [("get_claims", {}), ("project_info", {}), ("search_notes", {"query": "none"}), ("guide", {}),
            ("guide", {"topic": "fork"}), ("guide", {"topic": "workflow"}), ("get_function", {"function": "g1", "section": "draft"}),
            ("get_function", {"function": "g3", "section": "matched"}), ("get_function", {"function": "g3"}),
            ("get_function", {"function": "g1", "section": "history"}), ("get_function", {"function": "g1", "section": "quality"}),
            ("get_function", {"function": "g1"}), ("get_function", {"function": "g2"})]


@pytest.mark.parametrize("name,arguments", DATABASE, ids=[f"{n}-{json.dumps(a)}" for n, a in DATABASE])
def test_what_a_fork_reads_from_its_database_is_the_apps(forked, name, arguments):
    s = forked
    s.gateway.guides = tool_reader.guides
    s.gateway.guided = set()
    s.gateway.changed()
    time.sleep(0.3)
    if name == "get_claims":
        s.net.claim_row(s.agent, "game", "g1") if not s.net.store.one("SELECT 1 FROM claims") else None
    same(s, name, arguments)


def test_an_open_functions_closer_attempt_in_a_fork(forked):
    """A fork's closer attempt is the kept one alone (its compiler_experiments records are judged by file compiler)."""
    from decompnet.app import profile_attempts

    s = forked
    proj = s.net.project_row("game")
    for name, score in (("g1", 9), ("g2", 300)):
        profile_attempts.keep(s.net, proj, s.net._function(name, "game"), "mwcc_242_81", ["-O4,p"], score, "int x;")
    s.gateway.changed()
    time.sleep(0.3)
    assert "A closer attempt (score 9) is kept under mwcc_242_81 -O4,p:" in text_of(same(s, "get_function", {"function": "g1"}))
    assert "A closer attempt (score 300)" in text_of(same(s, "get_function", {"function": "g2"}))  # (no saved best)


def test_notes_and_votes_of_a_fork_are_written_by_the_gateway(forked):
    s = forked
    routes = tool_reader.routes(s.net, SimpleNamespace(assignments={s.agent.id: "game"}), SimpleNamespace(data={}))
    assert s.agent.id in routes["writers"]
    reply = call(s.gateway.url, s.token, "add_note", {"text": "a finding about g1", "function": "g1"})
    assert text_of(reply) == "Noted. Other agents will see it when they open g1."
    assert s.reached == []
    row = s.net.store.one("SELECT text FROM notes")
    assert row["text"] == "a finding about g1"
    same(s, "search_notes", {"query": "finding"})


@pytest.mark.parametrize("name,arguments", [("get_assembly", {"function": "g1"}), ("get_context", {}), ("read_data", {"what": "x"}),
                                            ("resolve_addresses", {"queries": ["g1"]}), ("file_status", {"path": "src/a.c"}),
                                            ("standins_for", {"what": "g1"}), ("get_function", {"function": "g1", "section": "brief"})])
def test_what_a_forks_build_tree_decides_stays_with_the_app(forked, name, arguments):
    from_app = call(forked.app, forked.token, name, arguments)
    forked.reached.clear()
    assert call(forked.gateway.url, forked.token, name, arguments) == from_app
    assert forked.reached == [name]


@pytest.mark.parametrize("case", ["no_root", "busy", "not_a_fork_for_files"])
def test_without_the_folder_or_in_a_busy_project_the_app_answers(forked, case):
    s = forked
    if case == "no_root":
        routes = route(s)
        del routes["projects"]["game"]["fork_root"]
        s.gateway.changed()
        time.sleep(0.3)
    elif case == "busy":
        route(s, **{})
        routes = tool_reader.routes(s.net, SimpleNamespace(assignments={s.agent.id: "game"}), SimpleNamespace(data={}))
        routes["busy"] = ["game"]
        s.state["routes"] = lambda: routes
        s.gateway.changed()
        time.sleep(0.3)
    else:
        route(s, fork=False)
    s.reached.clear()
    from_gateway = call(s.gateway.url, s.token, "read_file", {"path": "src/a.c"})
    assert s.reached == ["read_file"]
    assert from_gateway == call(s.app, s.token, "read_file", {"path": "src/a.c"})


def test_the_routes_name_a_forks_folder_once_its_platform_is_known(forked):
    routes = tool_reader.routes(forked.net, SimpleNamespace(assignments={forked.agent.id: "game"}), SimpleNamespace(data={}))
    assert routes["projects"]["game"]["fork"] and routes["projects"]["game"]["fork_root"] == str(forked.repo)
    with forked.net.store.tx() as db:
        db.execute("UPDATE projects SET config=json_remove(config,'$.platform')")
    forked.net.__dict__.pop("_fork_slugs", None)
    routes = tool_reader.routes(forked.net, SimpleNamespace(assignments={forked.agent.id: "game"}), SimpleNamespace(data={}))
    assert "fork_root" not in routes["projects"]["game"]
