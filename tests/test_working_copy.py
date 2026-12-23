"""A project's working copy in the temp folder (ForkProject.working_copy, save), with no compiler: what's copied, linked,
saved and made again. tests/test_tries_in_temp.py has the engine's side, with Visual C++."""

import json
import os
import shutil
import struct
import threading
from types import SimpleNamespace

import pytest

from decompnet import compiler
from decompnet.forks.project import ForkError, ForkProject, _in_folder

FILES = {"src/auto/a.cpp": "int a;", "include/common.h": "typedef int s32;", "config/game/functions.json": "{}",
         "tools/configure.py": "", "build.ninja": "rule cl", "objdiff.json": "{}", ".ninja_log": "# ninja log v7",
         "orig/game.exe": "MZ", "build/game/target/a.obj": "target", "build/game/src/auto/a.obj": "object",
         "build/game/configure.facts": "facts", "build/game/game.exe": "rebuilt", "README.md": "notes"}


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "game"
    manifest = {"created": "from scratch", "platform": "pc", "version": "game"}
    for name, text in {**FILES, ".decomp.wtf.json": json.dumps(manifest)}.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    ram = tmp_path / "ram disk"
    ram.mkdir()
    compiler.configure_compile_dir(str(ram))
    return ForkProject(root)


def _texts(root):
    return {p.relative_to(root).as_posix(): p.read_text() for p in root.rglob("*") if p.is_file()}


def test_the_copy_has_what_a_build_needs_and_the_project_gets_only_what_is_saved(project, tmp_path):
    copy, stale = project.working_copy()
    assert stale and copy.home == project.root and (tmp_path / "ram disk").resolve() in copy.root.parents
    for name in FILES:  # (the rebuilt program is the project's, the README no build's)
        assert (copy.root / name).exists() == (name not in ("build/game/game.exe", "README.md")), name
    obj = "build/game/src/auto/a.obj"
    assert (copy.root / obj).stat().st_mtime_ns == (project.root / obj).stat().st_mtime_ns  # (ninja goes by it)
    assert project.working_copy()[1] is True and project.current_copy() is None  # until it's built
    copy.copy_built()
    assert project.working_copy()[1] is False and project.current_copy().root == copy.root

    before = _texts(project.root)
    for name in ("src/auto/a.cpp", obj, ".ninja_log", "config/game/functions.json"):
        (copy.root / name).write_text("a try's")
    assert project.working_copy()[1] is False and (copy.root / "src/auto/a.cpp").read_text() == "a try's"
    assert _texts(project.root) == before
    (copy.root / "include/new.h").write_text("new")
    assert copy.save(["src/auto/a.cpp", "include/new.h"]).root == project.root
    assert _texts(project.root) == {**before, "src/auto/a.cpp": "a try's", "include/new.h": "new"}
    assert project.working_copy()[1] is False  # what was saved isn't copied back


def test_what_changes_in_the_project_is_copied_again(project):
    copy, _ = project.working_copy()
    copy.copy_built()
    (project.root / "include/common.h").write_text("typedef long s32;")
    assert project.current_copy() is None and project.current_copy(as_it_is=True).root == copy.root
    (project.root / "src/auto/b.cpp").write_text("int b;")
    assert project.working_copy()[1] is True
    assert (copy.root / "include/common.h").read_text() == "typedef long s32;" and (copy.root / "src/auto/b.cpp").exists()
    copy.copy_built()
    (project.root / "src/auto/b.cpp").unlink()
    assert project.working_copy()[1] is True and not (copy.root / "src/auto/b.cpp").exists()


def test_removing_the_copy_never_reaches_the_project(project):
    """A restart that empties a RAM disk, and the app's own clean-up when it quits: orig/ and target/ are links."""
    before = _texts(project.root)
    copy, _ = project.working_copy()
    shutil.rmtree(copy.root)
    assert _texts(project.root) == before
    copy, stale = project.working_copy()
    assert stale and (copy.root / "orig/game.exe").read_text() == "MZ"
    compiler.remove_header_caches()
    assert not copy.root.exists() and _texts(project.root) == before


@pytest.mark.parametrize("path", ["../x", "src/../../x", "/x", *(["\\x", "Q:x", "C:\\x"] if os.name == "nt" else [])])
def test_a_path_outside_the_project_is_never_saved(project, path):
    """On Windows neither "/x" nor "Q:x" (another drive's) is an absolute path, and both lead out of the folder they're
    joined to."""
    copy, _ = project.working_copy()
    before = _texts(project.root)
    (copy.root / "src/auto/a.cpp").write_text("a try's")
    with pytest.raises(ForkError, match="outside the project"):
        copy.save(["src/auto/a.cpp", path])
    assert _texts(project.root) == before


@pytest.mark.parametrize("fails", ["copy", "replace"])
def test_a_save_that_fails_half_way_changes_nothing(project, monkeypatch, fails):
    """A full disk, or a file another program holds open: the project keeps what it had, every file of it."""
    copy, _ = project.working_copy()
    copy.copy_built()
    before = _texts(project.root)
    names = ["src/auto/a.cpp", "include/new.h", "config/game/functions.json"]
    for name in names:
        (copy.root / name).write_text("a try's")
    module, name = (shutil, "copy") if fails == "copy" else (os, "replace")
    real, calls = getattr(module, name), []

    def third_fails(*args):
        calls.append(args)
        if len(calls) == 3:
            raise OSError(28, "No space left on device")
        return real(*args)
    with monkeypatch.context() as m:
        m.setattr(module, name, third_fails)
        with pytest.raises(OSError, match="No space"):
            copy.save(names)
    assert _texts(project.root) == before
    project.working_copy()  # the copy is the project's again, not what couldn't be saved
    assert (copy.root / names[0]).read_text() == before[names[0]] and not (copy.root / names[1]).exists()


def test_an_edit_made_in_the_project_during_a_try_is_taken_before_the_next(project):
    copy, _ = project.working_copy()
    (copy.root / "src/auto/a.cpp").write_text("a try's")
    copy.take("src/auto/a.cpp")
    assert (copy.root / "src/auto/a.cpp").read_text() == "a try's"
    (project.root / "src/auto/a.cpp").write_text("someone's edit")
    copy.take("src/auto/a.cpp")
    assert (copy.root / "src/auto/a.cpp").read_text() == "someone's edit"


def test_with_no_room_for_a_copy_the_project_builds_in_itself_and_no_half_copy_is_left(project, monkeypatch, tmp_path):
    def full(source, dest, **_):
        dest.mkdir(parents=True)
        (dest / "half").write_text("half a copy")
        raise OSError(28, "No space left on device")
    monkeypatch.setattr("decompnet.forks.project.shutil.copytree", full)
    assert project.working_copy() is None
    assert not list((tmp_path / "ram disk").rglob("half"))


@pytest.fixture
def engine(project):
    """The engine's part in it, building nothing: (engine, what it was asked to build)."""
    from collections import defaultdict

    from decompnet.app.forkengine import ForkEngine, _TreeLock

    eng, built = ForkEngine.__new__(ForkEngine), []
    eng._mlock, eng._trees, eng._build_locks = threading.Lock(), defaultdict(_TreeLock), defaultdict(threading.Lock)
    eng.get = lambda slug: ({"id": 1}, project, {"ready": True})
    eng._build_all = lambda proj, fp: built.append(fp.root)
    return eng, built


def test_the_copy_is_brought_up_to_date_only_while_no_try_is_under_way(project, engine):
    """A refresh wrote over the file another thread's try was in, or built it while objdiff read its object."""
    eng, built = engine
    copy = eng.work("game")[1]
    assert built == [project.root, copy.root]
    built.clear()
    tree, tried = eng._tree({"id": 1}), copy.root / "src/auto/a.cpp"
    other = threading.Thread(target=eng.work, args=("game",), daemon=True)
    with tree.shared():
        tried.write_text("a try's")
        (project.root / "src/auto/a.cpp").write_text("someone's edit")
        other.start()
        other.join(0.3)
        assert other.is_alive() and tried.read_text() == "a try's" and built == []
        # what the try itself calls gets the copy as it is, though another thread waits for the tree
        assert eng.work("game")[1].root == copy.root and tried.read_text() == "a try's"
    other.join(10)
    assert not other.is_alive() and tried.read_text() == "someone's edit" and built == [copy.root]
    (project.root / "include/common.h").write_text("typedef long s32;")
    with tree.exclusive():  # a room's pull
        eng.work("game")
    assert built == [copy.root, copy.root]


def test_a_new_copy_starts_with_the_projects_objects_built(project, engine):
    """What was out of date in the project was built again in the copy at every start of the app, and went with it."""
    eng, _ = engine
    obj = project.root / "build/game/src/auto/a.obj"
    eng._build_all = lambda proj, fp: obj.write_text("built") if fp.home is None else None
    assert (eng.work("game")[1].root / "build/game/src/auto/a.obj").read_text() == "built"
    obj.write_text("the next start's")
    compiler.remove_header_caches()  # the app quits
    eng._build_all = lambda proj, fp: None
    assert (eng.work("game")[1].root / "build/game/src/auto/a.obj").read_text() == "the next start's"


def test_a_unit_with_no_object_builds_as_in_the_project(project, engine, monkeypatch):
    eng, _ = engine
    copy = eng.work("game")[1]
    monkeypatch.setattr(ForkProject, "build_units", lambda self, units: [(False, "no object") for _ in units])
    assert eng._build_units({"id": 1}, copy, [SimpleNamespace(base=None)]) == [(False, "no object")]


def _deps(*paths, extra=b""):
    """ninja's .ninja_deps: each path's record, then one saying the first was built from the others."""
    records = [b"# ninjadeps\n", struct.pack("<I", 4)]
    for i, path in enumerate(paths):
        data = path.encode() + bytes(-len(path.encode()) % 4)
        records.append(struct.pack("<I", len(data) + 4) + data + struct.pack("<I", ~i & 0xFFFFFFFF))
    ids = struct.pack(f"<Iq{len(paths) - 1}I", 0, 123456789, *range(1, len(paths)))
    return b"".join(records) + struct.pack("<I", 1 << 31 | len(ids)) + ids + extra


@pytest.mark.parametrize("kind", ["ninja's", "the compiler's"])
def test_a_header_recorded_by_absolute_path_is_the_copys_own(project, kind):
    """An object built in the project was built from the project's header, by absolute path: in the copy that header
    never changes, so an edit of the copy's rebuilt nothing."""
    header = f"{project.root.resolve().as_posix()}/include/common.h"
    obj, source, depfile = "build/game/src/auto/a.o", "src/auto/a.cpp", "build/game/src/auto/a.d"
    if kind == "ninja's":
        (project.root / ".ninja_deps").write_bytes(_deps(obj, source, header, extra=b"\x10\0"))  # (cut short: a crash)
    else:
        (project.root / depfile).write_text(f"{obj}: {source} \\\n\t{header}\n")
    copy, _ = project.working_copy()
    if kind == "ninja's":
        assert (copy.root / ".ninja_deps").read_bytes() == _deps(obj, source, f"{copy.root.as_posix()}/include/common.h")
    else:
        assert (copy.root / depfile).read_text() == f"{obj}: {source} \\\n\tinclude/common.h\n"
        assert header in (project.root / depfile).read_text()


def test_a_header_recorded_somewhere_else_is_left_out_so_its_object_is_built_again(project):
    """A project that was moved, or a record of a ninja this doesn't know."""
    ninja, depfile = project.root / ".ninja_deps", "build/game/src/auto/a.d"
    (project.root / depfile).write_text("a.o: a.c \\\n\t/old/place/include/common.h\n")
    for data in (_deps("a.o", "a.c", "/old/place/include/common.h"), _deps("a.o", "a.c").replace(b"\4", b"\5", 1)):
        ninja.write_bytes(data)
        copy, _ = project.working_copy()
        assert not (copy.root / ".ninja_deps").exists() and not (copy.root / depfile).exists()
        assert ninja.read_bytes() == data and (project.root / depfile).exists()
        shutil.rmtree(copy.root)


def test_a_windows_path_is_known_whatever_its_slashes():
    root = _in_folder("C:\\Users\\me\\My Game")
    for path in ("C:/Users/me/My Game/include/common.h", "C:\\Users\\me\\My Game\\include/common.h"):
        assert root.sub("", path) == "include/common.h"
    assert root.sub("", "C:/Users/me/My Game 2/include/common.h") == "C:/Users/me/My Game 2/include/common.h"


def test_a_build_that_names_the_copy_is_not_saved_in_the_project(project):
    copy, _ = project.working_copy()
    (copy.root / "src/auto/a.cpp").write_text("kept")
    (copy.root / "build.ninja").write_text(f"build build.ninja: configure {copy.root}/tools/configure.py")
    copy.save(["src/auto/a.cpp"])
    assert (project.root / "src/auto/a.cpp").read_text() == "kept"
    assert (project.root / "build.ninja").read_text() == FILES["build.ninja"]
    (copy.root / "build.ninja").write_text("rule other")
    copy.save([])
    assert (project.root / "build.ninja").read_text() == "rule other"


@pytest.mark.parametrize("platform, split, game, rebuilt", [
    ("gc", ("obj", "asm"), "orig/game/sys/main.dol", ("main.dol", "main.elf", "mod/mod.rel")),
    ("nds", ("delinks",), "extract/baserom.nds", ("game.nds", "arm9.o.xMAP")), ("ps4", ("target",), "orig/game.elf", ())])
def test_each_consoles_layout(project, platform, split, game, rebuilt):
    """What its tools split off the original and the game itself are links; the rebuilt game, as big, isn't there."""
    root, built = project.root, project.root / "build" / "game"
    for folder in (root / "orig", built / "target"):
        shutil.rmtree(folder)
    names = [game, *(f"build/game/{d}/a.o" for d in split)]
    for name in (*names, "configure.py", *(f"build/game/{r}" for r in rebuilt)):
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text("the original's")
    manifest = json.loads((root / ".decomp.wtf.json").read_text())
    (root / ".decomp.wtf.json").write_text(json.dumps({**manifest, "platform": platform}))
    assert project.builds_in_copy
    copy, _ = project.working_copy()
    for name in names:
        assert (copy.root / name).samefile(root / name), name
    assert (copy.root / "configure.py").exists() and not (copy.root / "configure.py").samefile(root / "configure.py")
    assert not [r for r in rebuilt if (copy.root / "build/game" / r).exists()]
