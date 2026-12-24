"""Pre-flight: a project is checked to build before helpers spend compiles on it. A project folder copied from
/home/olduser to /home/sam still ran /home/olduser/.local/share/uv/tools/decompnet/bin/python in its build.ninja,
and every compile failed with "/bin/sh: 1: ...: not found" (five compiles, two sessions that then quit)."""

import json
import shlex
import sys
import time
import types
from pathlib import Path

import pytest

from decompnet.app import agents as agents_mod
from decompnet.app.engine import RomNetwork
from decompnet.forks.project import ForkProject, _ninja_lines

GONE = "/home/olduser/.local/share/uv/tools/decompnet/bin/python"


def _project(tmp_path, fixes: bool):
    root = tmp_path / "ws" / "p"
    (root / "tools").mkdir(parents=True)
    (root / "objdiff.json").write_text(json.dumps({"units": []}))
    (root / ".decomp.wtf.json").write_text(json.dumps({"platform": "pc", "setup": [["python", "tools/configure.py"]]}))
    (root / "build.ninja").write_text(f"PY = {GONE}\ncflags = /O2 /G6 /DNDEBUG\nrule cc\n  command = $PY tools/x.py\n")
    py = "sys.executable" if fixes else repr(GONE)
    (root / "tools" / "configure.py").write_text(
        "import sys\nopen('build.ninja', 'w').write('PY = ' + " + py + " + '\\nrule cc\\n  command = $PY x\\n')\n")
    return root


def test_build_problem_finds_programs_build_ninja_runs_that_arent_here(tmp_path):
    root = _project(tmp_path, fixes=True)
    fp = ForkProject(root)
    why = fp.build_problem()
    assert why is not None and GONE in why and "/O2" not in why  # MSVC flags aren't paths
    tool = (root / "tools" / "configure.py").as_posix()  # a program that's here, by absolute path on any system
    (root / "build.ninja").write_text(f"PY = {sys.executable}\nrule cc\n  command = {tool} x\n")
    assert fp.build_problem() is None
    (root / "objdiff.json").unlink()
    assert "objdiff.json" in fp.build_problem()


def test_build_problem_keeps_a_path_with_spaces_whole(tmp_path):
    """#320: macOS keeps this app's toolchains in ~/Library/Application Support, and the first word of a
    command ended at the space, so a project that built fine looked broken."""
    tool = tmp_path / "My Tools" / "cc"
    tool.parent.mkdir(parents=True)
    tool.write_text("#!/bin/sh\n")
    gone = "/home/olduser/No Such Tool/cc"  # not here on any system, and /-rooted: the check reads only those
    root = tmp_path / "ws" / "p"
    root.mkdir(parents=True)
    (root / "objdiff.json").write_text(json.dumps({"units": []}))
    fp = ForkProject(root)
    escaped = tool.as_posix().replace(" ", "$ ")
    for ninja in (f'rule cc\n  command = "{tool}" -c $in\n',  # shell-quoted: the DS template's style
                  f'rule cc\n  command = "{escaped}" -c $in\n',  # ninja's escape too: ninja reads it before sh
                  f"rule cc\n  command = {shlex.join([tool.as_posix(), '-c'])} $in\n",  # single-quoted: PC/PS4's q()
                  f'PY = "{tool}"\nrule cc\n  command = $PY -c $in\n'):  # a top-level variable too
        (root / "build.ninja").write_text(ninja)
        assert fp.build_problem() is None, ninja
    for ninja in (f'rule cc\n  command = "{gone}" -c $in\n',
                  f"rule cc\n  command = {shlex.join([gone, '-c'])} $in\n"):  # single-quoted, checked on Windows too
        (root / "build.ninja").write_text(ninja)
        why = fp.build_problem()
        assert why is not None and gone in why, ninja  # the whole path, not its start at the space
    (root / "build.ninja").write_text('rule cc\n  command = "/home/olduser/No$ Such$:Tool/cc" -c $in\n')
    why = fp.build_problem()
    assert why is not None and "/home/olduser/No Such:Tool/cc" in why  # ninja's $  and $: undone
    # outside quotes ninja's "$ " is a space sh splits at: ninja runs /home/olduser/My, and says
    # "/bin/sh: 1: /home/olduser/My: not found", so pre-flight names that
    (root / "build.ninja").write_text("rule cc\n  command = /home/olduser/My$ Tools/cc -c $in\n")
    why = fp.build_problem()
    assert why is not None and "/home/olduser/My," in why


def test_ninja_lines_go_on_by_the_dollars_at_a_lines_end():
    """A line goes on only when it ends in an odd number of $ ($$ is a dollar), and goes on as many times as it's
    wrapped: each read here is what ninja 1.13 reads."""
    assert _ninja_lines("  command = echo a $\n    b $\n    c\nbuild o: r") == ["  command = echo a b c", "build o: r"]
    assert _ninja_lines("X = a$$\nY = b") == ["X = a$$", "Y = b"]  # a dollar at the end: a line of its own
    assert _ninja_lines("X = a$$$\n    b\nY = c") == ["X = a$$b", "Y = c"]  # a dollar, then a $ that goes on


def test_ninja_lines_joins_a_long_wrapped_line_in_one_go():
    """A program of 32,164 functions has a build line naming every object, which ninja_syntax wraps into about
    20,000 lines. Joining the whole line again for each one took a minute, with the interpreter's lock held, on
    every attempt (build_problem): the app stopped answering. Each piece is joined once now."""
    objs = [f"build/auto/text_{i:08X}.obj" for i in range(32164)]
    wrapped, line = [], "build all_source: phony"
    for obj in objs:
        if len(line) + 1 + len(obj) > 76:
            wrapped.append(line + " $")
            line = "    " + obj
        else:
            line += " " + obj
    text = "\n".join(wrapped + [line, "build o: r"])
    start = time.monotonic()
    lines = _ninja_lines(text)
    assert time.monotonic() - start < 5  # (about 20 ms; the old join took 60 s)
    assert lines == ["build all_source: phony " + " ".join(objs), "build o: r"]


def test_ninja_lines_reads_a_line_its_pieces_make_a_comment_and_a_last_dollar_as_before():
    """A line that's only spaces and a "$" goes on, and a "#" after it starts a comment, which doesn't go on. A
    file that ends on a "$" keeps it."""
    assert _ninja_lines(" $\n# a $\nb") == [" # a $", "b"]
    assert _ninja_lines("X = a $") == ["X = a $"]


def test_build_problem_names_a_twice_wrapped_path_whole(tmp_path):
    """ninja_syntax wraps again when what's left is still past its width: a path with two spaces can end two
    lines in "$", and the missing program is named from all three."""
    root = tmp_path / "ws" / "p"
    root.mkdir(parents=True)
    (root / "objdiff.json").write_text(json.dumps({"units": []}))
    (root / "build.ninja").write_text('rule cc\n  command = "/home/olduser/Library/Application $\n'
                                      '      Support/My $\n      Tools/cc" -c $in\n')
    why = ForkProject(root).build_problem()
    assert why is not None and "/home/olduser/Library/Application Support/My Tools/cc" in why


def test_build_problem_doesnt_go_on_from_a_comment(tmp_path):
    """ninja never goes on from a comment, even one ending in "$": the line after it is a line of its own, so its
    program is still checked. And after a "$" that does go on, ninja strips only spaces: a tab stays."""
    root = tmp_path / "ws" / "p"
    root.mkdir(parents=True)
    (root / "objdiff.json").write_text(json.dumps({"units": []}))
    fp = ForkProject(root)
    for ninja in (f"# the Python configure.py found $\nPY = {GONE}\nrule cc\n  command = $PY x\n",  # top level
                  f"rule cc\n  # its compiler $\n  command = {GONE} x\n"):  # and in a rule
        (root / "build.ninja").write_text(ninja)
        why = fp.build_problem()
        assert why is not None and GONE in why, ninja
    (root / "build.ninja").write_text('rule cc\n  command = "/home/olduser/No $\n\tSuch/cc" x\n')
    why = fp.build_problem()
    assert why is not None and "/home/olduser/No \tSuch/cc" in why


def _ninja_syntax():
    """The ninja_syntax.py the DS template writes build.ninja with (its tools/, not an import path)."""
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "ninja_syntax", Path(__file__).parents[1] / "src/decompnet/consoles/nds/project_template/tools/ninja_syntax.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _wrap_width(command: str) -> int:
    """The width a long home gives at 78 columns: the last space before it is the one in "Application Support"
    (tmp_path's own length would move it)."""
    return len("  command = ") + command.index(" ") + len(" $") + 1


def _wrapped_project(tmp_path, program: str) -> ForkProject:
    root = tmp_path / "ws" / "p"
    root.mkdir(parents=True, exist_ok=True)
    (root / "objdiff.json").write_text(json.dumps({"units": []}))
    command = f'"{program}" rom extract --rom $in --output-path extract/aekx'
    with open(root / "build.ninja", "w", encoding="utf-8") as f:
        _ninja_syntax().Writer(f, width=_wrap_width(command)).rule("extract", command)
    assert "Application $\n" in (root / "build.ninja").read_text()  # it really was wrapped inside the quotes
    return ForkProject(root)


def test_build_problem_names_a_missing_ninja_syntax_wrapped_path_whole(tmp_path):
    """#320 as the DS template writes it: ninja_syntax wraps a command past 78 columns at its last space before
    that, which in a long "~/Library/Application Support/..." is the one inside the quotes, so the line ended at
    "Application $" and the path went on, indented, on the next line."""
    gone = "/home/olduser/Library/Application Support/decompnet/toolchains/dsd/dsd"
    why = _wrapped_project(tmp_path, gone).build_problem()
    assert why is not None and gone in why  # the whole path, joined back from both lines


@pytest.mark.skipif(sys.platform == "win32", reason="the check reads only /-rooted paths, and Windows' are C:\\...")
def test_build_problem_finds_a_ninja_syntax_wrapped_path_thats_here(tmp_path):
    """#320: the same wrapped line, the program there, is no problem (it paused agents before every session)."""
    tool = tmp_path / "Users" / "francescanaclerio" / "Library" / "Application Support" / "decompnet" / "dsd" / "dsd"
    tool.parent.mkdir(parents=True)
    tool.write_text("#!/bin/sh\n")
    assert _wrapped_project(tmp_path, str(tool)).build_problem() is None


def test_preflight_and_helpers_start_on_a_toolchain_path_with_a_space(tmp_path):
    """#320, the whole road at once: a macOS DS project's configure.py writes build.ninja through the
    template's ninja_syntax, running a tool from ~/Library/Application Support (wrapped inside the
    quotes, as a long home does), and pre-flight — which had just reconfigured the project, another
    computer's paths in its build.ninja — must let a helper start a session, not pause it on a path
    cut off at the space."""
    tool = tmp_path / "Library" / "Application Support" / "decompnet" / "toolchains" / "mwccarm" / "mwccarm"
    tool.parent.mkdir(parents=True)
    tool.write_text("#!/bin/sh\n")
    root = tmp_path / "ws" / "p"
    (root / "tools").mkdir(parents=True)
    (root / "objdiff.json").write_text(json.dumps({"units": []}))
    (root / ".decomp.wtf.json").write_text(json.dumps({"platform": "pc", "setup": [["python", "tools/configure.py"]]}))
    (root / "build.ninja").write_text(f"PY = {GONE}\nrule cc\n  command = $PY -c $in\n")  # another computer's
    (root / "tools" / "ninja_syntax.py").write_text(Path(_ninja_syntax().__file__).read_text(encoding="utf-8"),
                                                     encoding="utf-8")
    command = f'"{tool.as_posix()}" -c $in -o $out'
    (root / "tools" / "configure.py").write_text(
        "import ninja_syntax\n"  # tools/, next to this script, as the DS template has it
        "with open('build.ninja', 'w', encoding='utf-8') as f:\n"
        f"    ninja_syntax.Writer(f, width={_wrap_width(command)}).rule('cc', {command!r})\n")
    net = RomNetwork(tmp_path / "d.db", tmp_path / "ws")
    net.forks._register("p", "P", "fork", root, {"kind": "fork", "ready": True, "platform": "pc"}, "x")
    assert net.forks.preflight("p") is None  # reconfigured, and its spaced paths check out
    text = (root / "build.ninja").read_text()
    assert "rule cc" in text and GONE not in text  # by running configure, not by skipping the check
    if sys.platform != "win32":
        assert "Application $\n" in text  # wrapped inside the quotes, as #320's build.ninja was
    fake = types.SimpleNamespace(net=net)
    assert agents_mod.Manager._build_problem(fake, "p") is None  # so a helper starts a session


def test_preflight_runs_the_setup_again_and_keeps_what_it_couldnt_fix(tmp_path):
    for fixes in (True, False):
        net = RomNetwork(tmp_path / f"d{fixes}.db", tmp_path / "ws")
        root = _project(tmp_path / str(fixes), fixes)
        net.forks._register("p", "P", "fork", root, {"kind": "fork", "ready": True, "platform": "pc"}, "x")
        why = net.forks.preflight("p")
        if fixes:
            assert why is None and sys.executable in (root / "build.ninja").read_text()
        else:
            assert why is not None and GONE in why
            assert net.forks.overview("p")["build_problem"] == why  # the project's page says so


def test_helpers_dont_start_a_session_on_a_project_that_doesnt_build(tmp_path):
    net = RomNetwork(tmp_path / "d.db", tmp_path / "ws")
    root = _project(tmp_path, fixes=False)
    net.forks._register("p", "P", "fork", root, {"kind": "fork", "ready": True, "platform": "pc"}, "x")
    fake = types.SimpleNamespace(net=net)
    assert GONE in agents_mod.Manager._build_problem(fake, "p")
    (root / "build.ninja").write_text(f"PY = {sys.executable}\n")
    assert agents_mod.Manager._build_problem(fake, "p") is None
