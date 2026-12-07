"""A project's own types reach its Ghidra drafts (forks/ghidra.decompile_object, Console.draft_types)."""
import json
from pathlib import Path

from decompnet import consoles
from decompnet.forks import ghidra


def test_ghidra_is_given_the_types_and_its_cache_tells_them_apart(tmp_path, monkeypatch):
    obj = tmp_path / "a.o"
    obj.write_bytes(b"\x7fELF object")
    given = []

    def run(binary, script, timeout, *, extra=()):
        given.append([Path(p).read_text() for p in extra[:2]])  # (the third: the packing)
        return [{"name": "func_00010000", "c": f"int f(void) {{ return {len(given)}; }}"}]
    monkeypatch.setattr(ghidra, "_run_script", run)
    monkeypatch.setattr(ghidra, "available", lambda: True)
    plain = ghidra.decompile_object(obj, tmp_path / "cache")
    typed = ghidra.decompile_object(obj, tmp_path / "cache", types=("typedef int T;", {"_D_000ADF6C": "T *"}))
    assert given == [[], ["typedef int T;", "_D_000ADF6C\tT *\n"]]
    assert plain != typed  # (the types are part of the cache key: a draft without them isn't reused)
    assert ghidra.decompile_object(obj, tmp_path / "cache", types=("typedef int T;", {"_D_000ADF6C": "T *"})) == typed
    assert len(given) == 2


def test_a_console_gives_no_types_unless_it_says_so():
    assert consoles.Console().draft_types(None) is None  # (drafts as before: Ghidra without the project's types)


def _pc_project(tmp_path, header, source="", names=None, machine=None):
    from types import SimpleNamespace

    (tmp_path / "config" / "us").mkdir(parents=True)
    info = {"units": {}, "names": names or {}, **({"machine": machine} if machine else {})}
    (tmp_path / "config" / "us" / "functions.json").write_text(json.dumps(info))
    (tmp_path / "include").mkdir()
    (tmp_path / "include" / "common.h").write_text(header)
    (tmp_path / "include" / "ghidra.h").write_text("typedef unsigned char undefined;\n")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.cpp").write_text(source)
    return SimpleNamespace(root=tmp_path, manifest={"version": "us"})


def test_a_pc_project_gives_ghidra_its_c_types_and_the_globals_declared_with_them(tmp_path):
    """The headers are C++: only what Ghidra's C parser reads goes to it, a declaration at a time, and only globals
    whose type is one of the project's own (an int is as Ghidra would guess it)."""
    from decompnet.consoles.pc.draft_types import CHUNK, PACKING

    header = """#ifndef COMMON_H
#define COMMON_H
#include <windows.h>
typedef struct Entity { int id; /* 0x0 */ short life; char name[8]; void (*think)(struct Entity *); } Entity;
class Town { public: int people; int gold; };
class Shop { public: void Sell(int item); int stock; };
struct Base2 : Entity { int extra; };
extern "C" {
extern Entity D_00402034[14];
}
extern Town *D_00403000;
extern int D_00404000;
extern Shop D_00405000;
#endif
"""
    fp = _pc_project(tmp_path, header, "Town gTowns[3];\nstatic Entity gPlayer;\nint func_00401000(void) { return 0; }\n",
                     names={"D_00406000": "gTowns", "D_00407000": "gPlayer"})
    got = consoles.get("pc").draft_types(fp)
    chunks = got["header"].split(CHUNK)
    assert any(c.startswith("typedef struct Entity {") and "(*think)" in c for c in chunks)
    assert any(c.startswith("struct Town {") and "public" not in c for c in chunks)
    assert not any("Shop" in c or "Base2" in c or "#" in c for c in chunks), "methods, bases and the preprocessor stay out"
    assert got["data"] == {"_D_00402034": "Entity[14]", "_D_00403000": "Town *", "_D_00406000": "Town[3]",
                           "_D_00407000": "Entity"}
    assert got["names"] == {"_D_00406000": "gTowns", "__D_00406000": "gTowns",
                            "_D_00407000": "gPlayer", "__D_00407000": "gPlayer"}
    assert got["packing"] == PACKING == 0  # Visual C++'s natural alignment, not Watcom's pack(1)


def test_a_64_bit_pc_projects_globals_have_no_underscore(tmp_path):
    fp = _pc_project(tmp_path, "struct S { long long a; };\nextern S D_140003000;\n", machine="x64")
    assert consoles.get("pc").draft_types(fp)["data"] == {"D_140003000": "S"}


def test_a_pc_project_without_types_of_its_own_gives_none(tmp_path):
    assert consoles.get("pc").draft_types(_pc_project(tmp_path, "extern int D_00402034;\n")) is None
    assert consoles.get("pc").draft_types(_pc_project(tmp_path / "b", "struct S { int a; };\n")) is None


def test_the_packing_reaches_ghidra_and_tells_the_cache_apart(tmp_path, monkeypatch):
    obj = tmp_path / "a.o"
    obj.write_bytes(b"\x7fELF object")
    given = []

    def run(binary, script, timeout, *, extra=()):
        given.append(list(extra[2:]))
        return [{"name": "f", "c": f"int f(void) {{ return {len(given)}; }}"}]
    monkeypatch.setattr(ghidra, "_run_script", run)
    monkeypatch.setattr(ghidra, "available", lambda: True)
    types = ("struct S { int a; };", {"_D_00402034": "S"})
    watcom = ghidra.decompile_object(obj, tmp_path / "cache", types=types)
    msvc = ghidra.decompile_object(obj, tmp_path / "cache", types=types, packing=0)
    assert given == [["1"], ["0"]] and watcom != msvc
