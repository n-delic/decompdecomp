"""String globals are named after their text at import (app/string_names.py), as Ghidra does."""

from decompnet.app import string_names
from decompnet.app.string_names import string_name
from tests.test_data_units import build


def test_a_string_names_itself_by_its_text_and_address():
    assert string_name('"Hello, world!\\n"', 0x8006235C) == "s_Hello_world_8006235C"
    assert string_name('"%s: %d\\000"', 0x80001000) == "s_s_d_80001000"
    assert string_name('"\\101BC"', 0x80001000) == "s_ABC_80001000"  # octal escape


def test_long_strings_end_on_a_whole_word():
    name = string_name('"The quick brown fox jumps over the lazy dog"', 0x80000010)
    assert name == "s_The_quick_brown_fox_80000010"


def test_strings_without_text_keep_their_address_name():
    for preview in ('"\\n"', '"%"', '"a"', '"\\344\\270\\255"', '""'):
        assert string_name(preview, 0x80000000) is None, preview


def test_unnamed_strings_are_renamed_once_and_others_left(tmp_path):
    net = build(tmp_path)
    proj = net.project_row("game")
    store = net.project_store(proj["id"])
    with store.tx() as db:
        db.execute("INSERT INTO context_versions(project_id, version, header, message, created_at, unit) "
                   "VALUES(?, 1, 'extern char D_80000600[];', 'basic types', 0, '')", (proj["id"],))
        for name, addr, kind, preview in (("D_80000600", 0x80000600, "string", '"Hello there\\n"'),
                                          ("gTitle", 0x80000610, "string", '"Kept name"'),
                                          ("D_80000620", 0x80000620, "string", '"\\n"'),
                                          ("D_80000630", 0x80000630, "data", '"Not a string"')):
            db.execute("INSERT INTO symbols(project_id,name,address,size,kind,preview) VALUES(?,?,?,8,?,?)",
                       (proj["id"], name, addr, kind, preview))
    net._syms.pop(proj["id"], None)
    assert string_names.name_strings(net, "game", log_fn=lambda *_: None) == 1
    names = {r["address"]: r["name"] for r in store.all("SELECT name, address FROM symbols WHERE address>=?", 0x80000600)}
    assert names == {0x80000600: "s_Hello_there_80000600", 0x80000610: "gTitle",
                     0x80000620: "D_80000620", 0x80000630: "D_80000630"}
    assert string_names.name_strings(net, "game", log_fn=lambda *_: None) == 0
