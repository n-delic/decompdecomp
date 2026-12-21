#!/usr/bin/env python3
"""Run only the tests a change affects.

    uv run python tools/affected_tests.py            what would run, and why
    uv run python tools/affected_tests.py --run      run them

There are about 14,000 tests. Picking test files by grepping for a module's name once chose so many for a one-query
change that the run passed twelve minutes. This reads the diff against origin/main (committed or not), finds the
functions it changes, and picks the test functions (not whole files) that name them, or that name a function calling
them when no test names them directly. The list is ranked and cut at a budget of test time, and what was left out is
said. It is a static reading of names, not coverage: a test that reaches the change through a long chain of calls is
not found, and a change it can't map to a test is reported so you can name one yourself.
"""
import argparse
import ast
import json
import math
import os
import re
import signal
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path

WORD = re.compile(r"[A-Za-z_]\w{2,}")
HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")
REMOVED = re.compile(r"^-\s*(?:async\s+)?(?:def|class)\s+(\w+)")
COMMON = 150        # a name this many tests mention says little: it counts only beside an import of the changed module
CALLER_DEPTH = 2    # callers of a changed function looked at when too few tests name it
ENOUGH = 3          # tests naming a public function, above which its callers aren't looked at
CLASS_WEIGHT = 0.2  # a class name stands for all of the class: a weak lead
CUT = 0.25          # tests scoring below this share of the best one are left out
UNKNOWN_SECONDS = 1.5   # assumed for a test that hasn't been timed yet


def git(root, *args):
    return subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, check=True).stdout


def changes(root, base):
    """{path: (changed line ranges of the new file, names of definitions the diff removes)}; None for a new file."""
    start = git(root, "merge-base", base, "HEAD").strip()
    found, path = {}, None
    for line in git(root, "diff", "-U0", "--no-color", "--no-ext-diff", "--src-prefix=a/", "--dst-prefix=b/", start).split("\n"):
        if line.startswith("diff --git "):
            path = line.rsplit(" b/", 1)[-1]
            found[path] = ([], set())
        elif path and (hunk := HUNK.match(line)):
            first, count = int(hunk[1]), int(hunk[2] if hunk[2] is not None else 1)
            found[path][0].append((max(first, 1), max(first, 1) + max(count, 1) - 1))
        elif path and (gone := REMOVED.match(line)):
            found[path][1].add(gone[1])
    for path in git(root, "ls-files", "--others", "--exclude-standard", "src", "tests", "tools", "gateway", ".claude").split("\n"):
        if path:
            found[path] = None
    return found


def definitions(tree):
    """(first line, last line, name) of every function, class and module or class level assignment."""
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            first = min([node.lineno, *(d.lineno for d in node.decorator_list)])
            yield first, node.end_lineno, node.name, type(node)
        if isinstance(node, (ast.Module, ast.ClassDef)):
            for child in node.body:
                if isinstance(child, (ast.Assign, ast.AnnAssign)):
                    for target in child.targets if isinstance(child, ast.Assign) else [child.target]:
                        if isinstance(target, ast.Name):
                            yield child.lineno, child.end_lineno, target.id, type(child)


def changed_names(source, ranges):
    """{name: weight} of the innermost definitions the line ranges touch (every definition for a new file: ranges
    None). Lines in __init__ and friends give the attributes they set; a class's own lines its name, weakly."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return {}
    spans = list(definitions(tree))
    bodies = [s for s in spans if s[3] in (ast.FunctionDef, ast.AsyncFunctionDef)]
    # A function inside a function is part of it: tests name the outer one ("read" alone says nothing).
    spans = [s for s in spans if not any(o[0] <= s[0] and s[1] <= o[1] and o != s for o in bodies)]
    if ranges is None:
        return {name: CLASS_WEIGHT if kind is ast.ClassDef else 1.0
                for _, _, name, kind in spans if not name.startswith("__")}
    names = {}
    for first, last in ranges:
        for line in range(first, last + 1):
            inside = [s for s in spans if s[0] <= line <= s[1]]
            if not inside:
                continue
            best = min(inside, key=lambda s: s[1] - s[0])
            found = [best[2]] if not best[2].startswith("__") else [
                n.attr for n in ast.walk(tree)
                if isinstance(n, ast.Attribute) and isinstance(n.ctx, ast.Store) and n.lineno == line]
            if not found:
                outer = [s for s in inside if s[3] is ast.ClassDef]
                found = [min(outer, key=lambda s: s[1] - s[0])[2]] if outer else []
                best = (0, 0, "", ast.ClassDef)
            for name in found:
                names[name] = max(names.get(name, 0), CLASS_WEIGHT if best[3] is ast.ClassDef else 1.0)
    return names


def mentions(node):
    """Every identifier a piece of code names: variables, attributes, arguments (fixtures) and words in strings."""
    words = set()
    for child in ast.walk(node):
        if isinstance(child, ast.Name):
            words.add(child.id)
        elif isinstance(child, ast.Attribute):
            words.add(child.attr)
        elif isinstance(child, ast.arg):
            words.add(child.arg)
        elif isinstance(child, ast.alias):
            words.update(child.name.split("."))
        elif isinstance(child, ast.Constant) and isinstance(child.value, str):
            words.update(WORD.findall(child.value))
    return words


def test_units(path, source):
    """{node id: (identifiers it names, itself or through the helpers and fixtures of its file)}, and what the file
    imports."""
    tree = ast.parse(source)
    functions, imports = {}, set()
    for node in tree.body:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            prefix = f"{node.module}." if isinstance(node, ast.ImportFrom) and node.module else ""
            imports.update(prefix + a.name for a in node.names)
            if prefix:
                imports.add(node.module)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            functions[node.name] = (node.name, mentions(node))
        elif isinstance(node, ast.ClassDef) and not node.name.startswith("Test"):
            functions[node.name] = (node.name, mentions(node))  # a stand-in the tests use
        elif isinstance(node, ast.ClassDef):
            for method in node.body:
                if isinstance(method, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    functions[f"{node.name}::{method.name}"] = (method.name, mentions(method))
    for node in ast.walk(tree):  # imports inside tests count for the module too
        if isinstance(node, ast.ImportFrom) and node.module:
            imports.add(node.module)
            imports.update(f"{node.module}.{a.name}" for a in node.names)
    helpers = {name: words for key, (name, words) in functions.items() if not name.startswith("test_")}
    units = {}
    for key, (name, words) in functions.items():
        if not name.startswith("test_"):
            continue
        seen, todo, all_words = set(), [words], set()
        while todo:
            current = todo.pop()
            all_words |= current
            for helper in current & helpers.keys():
                if helper not in seen:
                    seen.add(helper)
                    todo.append(helpers[helper])
        units[f"{path}::{key}"] = all_words
    return units, imports


def callers(root, names):
    """{name: {functions of src/ that call or refer to it}}."""
    out = defaultdict(set)
    pattern = re.compile(r"\b(" + "|".join(map(re.escape, names)) + r")\b") if names else None
    for file in sorted((root / "src").rglob("*.py")):
        source = file.read_text(encoding="utf-8", errors="replace")
        if not pattern or not pattern.search(source):
            continue
        try:
            tree = ast.parse(source)
        except SyntaxError:
            continue
        owner = {id(child): node.name for node in ast.walk(tree) if isinstance(node, ast.ClassDef)
                 for child in node.body}
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            above = node.name if not node.name.startswith("__") else owner.get(id(node))
            if not above:
                continue
            for child in ast.walk(node):
                used = child.id if isinstance(child, ast.Name) else child.attr if isinstance(child, ast.Attribute) else None
                if used in names and used != node.name:
                    out[used].add((above, above != node.name))
    return out


def module_of(path):
    parts = Path(path).with_suffix("").parts
    parts = parts[1:] if parts[0] == "src" else parts
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


def distinctive(name):
    """Whether a name is likely this code's own: more than one word (snake_case or CapWords)."""
    return "_" in name.strip("_") or (name[:1] != name[:1].lower() and name[1:] != name[1:].upper()
                                      and name[1:] != name[1:].lower())


def select(root, changed):
    """(ranked [(score, node id, reason)], whole test files that changed, notes about what couldn't be mapped)."""
    root = Path(root)
    names, modules, files, notes, whole, rust = {}, set(), set(), [], [], False
    for path, change in changed.items():
        file = root / path
        if path.startswith("tests/") and path.endswith(".py"):
            if file.is_file() and Path(path).name.startswith("test_"):
                whole.append(path)
            elif file.is_file():
                modules.add(module_of(path))  # a helper or conftest: the tests that import it
                found = changed_names(file.read_text(encoding="utf-8"), change[0] if change else None)
                names.update({n: (w, path) for n, w in found.items()})
        elif path.endswith(".rs") or path.endswith("Cargo.toml"):
            rust = True
        elif path.endswith(".py"):
            modules.add(module_of(path))
            found = dict.fromkeys(change[1], 1.0) if change else {}
            if file.is_file():
                found.update(changed_names(file.read_text(encoding="utf-8"), change[0] if change else None))
            if not found:
                notes.append(f"{path}: no changed definition (imports or comments only?)")
            names.update({n: (w, path) for n, w in found.items()})
        elif not path.endswith(".md"):
            files.add(Path(path).name)
    if rust:
        notes.append("Rust changed: also run `cargo test` in gateway/ for the changed modules")

    tests, imported = {}, {}
    for file in sorted((root / "tests").glob("test_*.py")):
        rel = file.relative_to(root).as_posix()
        try:
            units, imports = test_units(rel, file.read_text(encoding="utf-8"))
        except (SyntaxError, UnicodeDecodeError):
            continue
        tests.update(units)
        imported[rel] = imports
    used = Counter(word for words in tests.values() for word in words)

    direct = set(names)
    # Callers, for what too few tests name: what reaches it is what tests exercise it.
    frontier = {n for n in names if used[n] < ENOUGH}
    for depth in range(1, CALLER_DEPTH + 1):
        if not frontier:
            break
        following = set()
        for name, above in callers(root, frontier).items():
            for caller, is_class in above:
                if caller not in names:
                    names[caller] = (0.4 ** depth * (CLASS_WEIGHT if is_class else 1), names[name][1])
                    if used[caller] < ENOUGH:
                        following.add(caller)
        frontier = following

    # A whole class is the last resort: with any function or constant of the change to go by, leave it out.
    if any(used[n] and w > CLASS_WEIGHT for n, (w, _) in names.items()) or whole:
        names = {n: (w, origin) for n, (w, origin) in names.items() if w > CLASS_WEIGHT * 0.5 and n[:1].islower()
                 or w > CLASS_WEIGHT or n.isupper()}

    stems = {m.rsplit(".", 1)[-1] for m in modules}
    ranked = []
    for node, words in tests.items():
        path = node.split("::", 1)[0]
        if path in whole:
            continue
        near = bool(imported[path] & modules) or any(
            Path(path).stem == f"test_{s}" or Path(path).stem.startswith(f"test_{s}_") for s in stems)
        score, best, why = 0.0, 0.0, ""
        for name in words & names.keys():
            weight, origin = names[name]
            # A script outside src/ is loaded by its path: its names count only in tests that name the script.
            if origin.startswith(("tools/", ".claude/", "packaging/", "projects/")) and Path(origin).stem not in words:
                continue
            # "fit", "read" or "forget" are anyone's words; so is a name half the tests mention.
            if not near and (used[name] > COMMON or not distinctive(name)):
                continue
            value = weight / math.log2(2 + used[name])
            score += value
            if value > best:
                best, why = value, f"names {name}"
        for name in words & files:
            score, why = score + 0.5, why or f"names {name}"
        for name in files:
            if name not in words and any(name in word for word in words):
                score += 0.5
        if score and near:
            score, why = score * 3, why + " and imports the module"
        if score:
            ranked.append((score, node, why))
    ranked.sort(key=lambda r: (-r[0], r[1]))
    ranked = [r for r in ranked if r[0] >= ranked[0][0] * CUT]
    for name, (_, origin) in names.items():
        if not used[name] and origin.startswith("src/") and name in direct:
            notes.append(f"no test names {name} ({origin})")
    return ranked, sorted(whole), notes


def fit(ranked, times, budget, limit):
    """The best-ranked tests whose timed (or assumed) seconds fit the budget, and how many were left out."""
    chosen, spent = [], 0.0
    for score, node, why in ranked:
        seconds = times.get(node, UNKNOWN_SECONDS)
        if len(chosen) >= limit or (chosen and spent + seconds > budget):
            continue
        chosen.append((score, node, why))
        spent += seconds
    return chosen, len(ranked) - len(chosen), spent


def timings(output):
    """{node id without its parameters: seconds}, from pytest's `--durations=0` lines."""
    out = defaultdict(float)
    for seconds, node in re.findall(r"^\s*([\d.]+)s (?:call|setup|teardown)\s+(\S+)", output, re.M):
        out[node.split("[", 1)[0]] += float(seconds)
    return dict(out)


def run(root, targets, wall, extra):
    command = [sys.executable, "-m", "pytest", "-q", "--durations=0", "--durations-min=0", *extra, *targets]
    process = subprocess.Popen(command, cwd=root, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                               start_new_session=os.name == "posix",
                               env=os.environ | {"DECOMP_TEST_PICKED": "1"})  # many changed test files are fine
    try:
        output, _ = process.communicate(timeout=wall)
        code = process.returncode
    except subprocess.TimeoutExpired:
        if os.name == "posix":
            os.killpg(process.pid, signal.SIGKILL)  # the workers and what they started, not just pytest
        else:
            process.kill()
        output, _ = process.communicate()
        code = 124
    shown = re.split(r"^=+ slowest durations =+$", output, maxsplit=1, flags=re.M)
    tail = re.findall(r"^(?:FAILED|ERROR) .*$|^=+ .*(?:passed|failed|error).* =+$", output, re.M)
    print(shown[0].rstrip())
    if len(shown) > 1:
        print("\n".join(tail))
    if code == 124:
        print(f"stopped after {wall:.0f} s: run fewer (--budget, --limit) or name the tests you need")
    return code, timings(output)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--base", default="origin/main")
    parser.add_argument("--run", action="store_true", help="run them (default: list them)")
    parser.add_argument("--budget", type=float, default=90, help="seconds of test time to pick, before workers share it")
    parser.add_argument("--limit", type=int, default=80, help="most test functions to pick")
    parser.add_argument("--wall", type=float, default=600, help="seconds after which a run is stopped")
    parser.add_argument("pytest_args", nargs="*", help="after --: passed to pytest")
    args = parser.parse_args(argv)
    root = Path(git(Path.cwd(), "rev-parse", "--show-toplevel").strip())
    ranked, whole, notes = select(root, changes(root, args.base))
    cache = (root / git(root, "rev-parse", "--git-common-dir").strip()) / "affected-tests-times.json"
    try:
        times = json.loads(cache.read_text())
    except (OSError, ValueError):
        times = {}
    chosen, left, spent = fit(ranked, times, args.budget, args.limit)
    for path in whole:
        print(f"{path}  (changed)")
    for _, node, why in chosen:
        print(f"{node}  ({why})")
    print(f"\n{len(whole)} changed test files and {len(chosen)} other tests (about {spent:.0f} s of test time)"
          + (f"; {left} lower-ranked tests left out (--budget, --limit)" if left else ""))
    for note in notes:
        print(f"note: {note}")
    targets = [*whole, *(node for _, node, _ in chosen)]
    if not targets:
        print("No test found for this change. Name one yourself, or say in the pull request that none ran.")
        return 0
    if not args.run:
        return 0
    code, measured = run(root, targets, args.wall, args.pytest_args)
    if measured:
        times.update(measured)
        cache.write_text(json.dumps(times))
    return code


if __name__ == "__main__":
    sys.exit(main())
