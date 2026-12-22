"""Where a game started from scratch builds (ForkProject.working_copy): in a copy in the temp folder, so the project's own
files are written only when something is kept. A deep search builds every variant it tries, and each one wrote the source
file, the object and ninja's log in the project's folder, on the disk."""

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from decompnet import compiler
from decompnet.app import compile_tools
from decompnet.forks import csource
from decompnet.forks.project import ForkError, ForkProject
from tests.test_pc import DEMO, EXE, GAME, MAP, _addresses, _by_address, needs_tools

pytestmark = needs_tools


@pytest.fixture(scope="module")
def imported(tmp_path_factory):
    from decompnet.app.engine import RomNetwork

    if not MAP.exists():
        subprocess.run([sys.executable, str(DEMO / "build.py")], check=True)
    work = tmp_path_factory.mktemp("tries")
    net = RomNetwork(work / "app.db", work)
    return net, net.import_rom(EXE, confirmed=True, log=lambda *_: None)


class Demo:
    """The demo project, and one of its functions: its C, and two versions with a wrong branch or two more."""

    def __init__(self, net, slug):
        self.net, self.slug, self.engine = net, slug, net.forks
        self.proj = net.project_row(slug)
        self.root = Path(self.proj["root"])
        self.agent = net.local_agent("tries")[0]
        row = next(r for r in net.store.all("SELECT * FROM functions WHERE project_id=?", self.proj["id"])
                   if _addresses()["clamp_s32"] in r["name"])
        self.name, self.unit = row["name"], row["unit"]
        self.source = ForkProject(self.root).unit(self.unit).source
        self.code = _by_address()(csource.get(GAME.read_text(), "clamp_s32"))
        self.near = self.code.replace("{", "{ if (lo == 77) return 5;", 1)
        self.far = self.near.replace("{", "{ if (hi == 99) return 6; if (hi == 98) return 7;", 1)

    def files(self) -> dict[str, tuple]:
        """Every file of the project with when it was last written (but git's, Python's caches, and the app's own notes:
        the index of the original's functions, made once in the background after an import)."""
        return {p.relative_to(self.root).as_posix(): (p.stat().st_mtime_ns, p.read_bytes())
                for p in self.root.rglob("*")
                if p.is_file() and not {".git", "__pycache__", ".decomp-wtf"} & set(p.parts)}

    def changed(self, before: dict) -> set[str]:
        after = self.files()
        return {f for f in before.keys() | after.keys() if before.get(f) != after.get(f)}

    def attempt(self, code, **how):
        return self.engine.attempt(self.agent, self.slug, self.name, code, **how)

    def percent(self) -> float:
        return self.engine.function_diff(self.slug, self.name)["percent"]


@pytest.fixture
def demo(imported):
    d = Demo(*imported)
    d.engine.work(d.slug)  # (its copy made)
    return d


def test_only_what_is_kept_is_written_in_the_project(demo):
    start = demo.files()
    # the permuter's: a run of variants, none kept, whatever they score
    with demo.engine.trial_run(demo.proj, demo.unit):
        scores = [demo.attempt(c, keep=False, quiet=0)["score"] for c in (demo.far, demo.near, demo.far)]
    assert scores[1] < scores[0] == scores[2]
    assert "BUILD ERROR" in demo.attempt(demo.code.replace("return", "retrun", 1), keep=False)["text"]
    assert demo.changed(start) == set()

    # an agent's: its first is kept, and a better one; one that's worse or no better isn't
    assert demo.attempt(demo.near)["score"] == scores[1]
    assert demo.changed(start) == {demo.source}
    first, percent = demo.files(), demo.percent()
    assert "worse than the best" in demo.attempt(demo.far)["text"]
    assert "no better than the best" in demo.attempt(demo.near.replace("77", "78"))["text"]
    assert demo.changed(first) == set() and demo.percent() == percent < 100
    assert demo.attempt(demo.code)["matched"]
    assert demo.changed(first) == {demo.source}
    assert demo.percent() == 100
    log = subprocess.run(["git", "log", "--oneline", "-1", "--", demo.source], cwd=demo.root, capture_output=True, text=True)
    assert "Match " in log.stdout


def test_an_edit_is_written_in_the_project_only_when_it_is_kept(demo):
    demo.attempt(demo.code)  # matched, so an edit can break it
    edit = lambda path, old, new: demo.engine.edit_file(demo.agent, demo.slug, path, old, new)  # noqa: E731
    start = demo.files()
    for path, old, new in ((demo.source, "", "int broken(void) { retrun 1; }"),  # doesn't compile
                           (demo.source, "if", "if (lo == 5) return 9; if"),  # costs the match
                           ("include/common.h", "", "#error no")):  # every file stops compiling
        text = (demo.root / path).read_text()
        if old:
            old = next(line for line in text.splitlines() if old in line and "#" not in line)
            new = "if (lo == 5) return 9;\n" + old
        assert edit(path, old, new).startswith("❌")
        assert demo.changed(start) == set(), path
        assert demo.percent() == 100
    assert edit("include/common.h", "", "typedef int kept_type;").startswith("✅")
    assert demo.changed(start) == {"include/common.h"}
    assert edit(demo.source, "", "/* kept */").startswith("✅")
    assert demo.changed(start) == {"include/common.h", demo.source}
    assert edit("include/more.h", "", "typedef int more_type;").startswith("✅")
    assert "include/more.h" in demo.changed(start) and not [f for f in demo.changed(start) if f.endswith((".obj", ".o"))]


def test_unmatching_writes_the_project_only_when_it_is_kept(demo, monkeypatch):
    from decompnet.network import NetworkError

    demo.attempt(demo.code)
    start = demo.files()
    with monkeypatch.context() as m:
        m.setattr(ForkProject, "diff", lambda *_: (_ for _ in ()).throw(ForkError("no diff")))
        with pytest.raises(NetworkError, match="undone"):
            demo.engine.unmatch(demo.slug, demo.name)
    assert demo.changed(start) == set()
    demo.engine.unmatch(demo.slug, demo.name)
    assert demo.changed(start) == {demo.source}
    assert demo.attempt(demo.code)["matched"]


def test_trying_compilers_that_do_not_match_writes_nothing_in_the_project(demo):
    row = next(r for r in demo.net.store.all("SELECT * FROM functions WHERE project_id=? AND status='open' ORDER BY id",
                                             demo.proj["id"]) if ForkProject(demo.root).unit(r["unit"]).source)
    wrong = re.sub(r"\bfunc_[0-9A-F]{8}\b", row["name"].lstrip("_@").split("@")[0], demo.near)
    other = next(c.id for c in __import__("decompnet.consoles", fromlist=["get"]).get("pc").project_compilers(
        ForkProject(demo.root)) if c.id != "MSVC/6.0")
    start = demo.files()
    said = demo.engine.try_compiler(demo.agent, demo.slug, row["name"], other, source=wrong)
    assert "stays with MSVC/6.0" in said, said
    assert demo.changed(start) == set()


def test_a_recipes_preview_writes_nothing_in_the_project(demo):
    start = demo.files()
    result = compile_tools.preview(demo.engine, demo.agent, demo.slug, demo.name, demo.near)
    assert not result["matched"], result["text"]
    assert demo.changed(start) == set()


def test_after_a_restart_the_copy_is_made_again_from_the_project(demo):
    """A RAM disk is empty then: the project has the source as it was kept, and objects from before."""
    demo.attempt(demo.code)
    copy = demo.engine.work(demo.slug)[1]
    start = demo.files()
    # (Windows deletes no open file, and the app holds the lock file beside its copies)
    shutil.rmtree(copy.root if os.name == "nt" else copy.root.parents[1])
    assert demo.percent() == 100
    assert demo.net.forks.sync(demo.slug, log=lambda *_: None)
    assert demo.net._function(demo.name, demo.slug)["status"] == "matched"
    assert demo.changed(start) == set()  # removing the copy never reached orig/ or target/ through its links


def test_a_kept_header_edit_is_built_at_the_first_start_after_it_and_not_at_the_next(demo, monkeypatch):
    demo.attempt(demo.code)
    assert demo.engine.edit_file(demo.agent, demo.slug, "include/common.h", "", "typedef int started;").startswith("✅")
    compiled, real = [], ForkProject._execute

    def execute(self, cmd, log, *args, **how):
        result = real(self, cmd, log, *args, **how)
        compiled.extend("copy" if self.home else "project" for line in result[1] if "tools/compile.py" in line)
        return result
    monkeypatch.setattr(ForkProject, "_execute", execute)
    for start in (1, 2):
        compiler.remove_header_caches()  # the app quit
        compiled.clear()
        demo.engine.work(demo.slug)
        assert set(compiled) == ({"project"} if start == 1 else set()), start
    assert demo.percent() == 100


def test_a_file_changed_outside_the_app_is_built_as_it_is(demo):
    demo.attempt(demo.code)
    path = demo.root / demo.source
    text = path.read_text()
    line = next(ln for ln in text.splitlines() if "if" in ln and "#" not in ln)
    path.write_text(text.replace(line, "if (lo == 5) return 9;\n" + line, 1))
    try:
        assert demo.percent() < 100
    finally:
        path.write_text(text)
    assert demo.percent() == 100


def test_an_edit_saved_while_a_try_builds_is_kept_and_nothing_is_recorded(demo, monkeypatch):
    """A try at a matched function and at an open one, an edit, and a compiler that matches, each with a file it would
    save changed by an editor while it builds."""
    from decompnet import consoles
    from decompnet.network import NetworkError

    demo.attempt(demo.code)
    source, compilers = demo.root / demo.source, next(demo.root.glob("config/*/file_compilers.json"))
    other = next(c.id for c in consoles.get("pc").project_compilers(ForkProject(demo.root)) if c.id != "MSVC/6.0")
    real = ForkProject.build_units

    def state():
        head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=demo.root, capture_output=True, text=True).stdout
        return (head, demo.net._function(demo.name, demo.slug)["status"],
                demo.net.store.one("SELECT COUNT(*) n FROM attempts")["n"])

    def refused(run, edited):
        text, before = edited.read_text(), state()

        def build(self, units, **how):
            result = real(self, units, **how)
            edited.write_text(text + "\n")
            return result
        with monkeypatch.context() as m:
            m.setattr(ForkProject, "build_units", build)
            with pytest.raises(NetworkError, match="changed in the project by something else"):
                run()
        assert edited.read_text() == text + "\n" and state() == before
        edited.write_text(text)
    refused(lambda: demo.attempt(demo.code.replace("{", "{ /* tidier */", 1)), source)
    refused(lambda: demo.engine.edit_file(demo.agent, demo.slug, demo.source, "", "/* an agent's */"), source)
    demo.engine.unmatch(demo.slug, demo.name)
    refused(lambda: demo.attempt(demo.code), source)
    refused(lambda: demo.engine.try_compiler(demo.agent, demo.slug, demo.name, other, source=demo.code), compilers)
    assert demo.attempt(demo.code)["matched"] and demo.percent() == 100


def test_the_rebuilt_program_has_what_was_kept(demo):
    demo.attempt(demo.code)
    assert demo.engine.check_rom(demo.slug, log=lambda *_: None)["identical"]
    assert demo.name.lstrip("_@").split("@")[0] in (next(demo.root.glob("build/*/rebuild.json"))).read_text()


def test_the_copy_is_in_the_compile_folder(demo, tmp_path):
    folder = tmp_path / "ram disk"
    folder.mkdir()
    compiler.configure_compile_dir(str(folder))
    copy = demo.engine.work(demo.slug)[1]
    assert folder in copy.root.parents and demo.percent()
    compiler.configure_compile_dir("")
    assert folder not in demo.engine.work(demo.slug)[1].root.parents


def test_a_fork_builds_in_its_own_folder(demo, monkeypatch):
    fp = ForkProject(demo.root)
    monkeypatch.setattr(ForkProject, "manifest", {**fp.manifest, "created": "a fork"})
    assert not fp.builds_in_copy
    assert os.path.samefile(demo.engine.work(demo.slug)[1].root, demo.root)


def test_objects_a_system_cleaned_from_its_temp_folder_are_built_again(demo):
    """macOS removes what wasn't read for 3 days from its temp folder, while the app runs: a report took the functions of
    a missing object as no longer matched."""
    demo.attempt(demo.code)
    copy = demo.engine.work(demo.slug)[1]
    copy.unit(demo.unit).base.unlink()
    demo.engine.sync(demo.slug, log=lambda *_: None)
    assert demo.net._function(demo.name, demo.slug)["status"] == "matched"
