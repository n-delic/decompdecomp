"""decompdecomp's own recipes for the compilers an exported build.py builds from source, for build.json."""
from __future__ import annotations

from pathlib import Path

RECIPES = "recipes"
# part["build"] -> the toolchains.py function that makes it. Their Intel releases aren't enough on Apple Silicon:
# GCC 2.7.2's crashes on some C that its native build compiles.
_RECIPES = {"gcc-2.7.2-kmc": "_build_gcc_kmc", "binutils-2.6-kmc": "_build_binutils_kmc",
            "gcc-papermario": "_build_gcc_papermario"}

_RECIPE_STAND_INS = '''"""decompdecomp's own recipes (toolchains.py) for compilers built from their pinned source, word for word."""
from __future__ import annotations

import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
from pathlib import Path


class ToolchainError(RuntimeError):
    pass


class limits:
    @staticmethod
    def capped(argv, *_, **__):
        return argv


_extract = None  # build.py's checked unpacking
'''


def recipe_files() -> dict[str, str]:
    """A module of those recipes and everything of toolchains.py's own that they use."""
    import ast

    from .. import toolchains

    text = Path(toolchains.__file__).read_text(encoding="utf-8")
    defined: dict[str, ast.stmt] = {}
    for node in ast.parse(text).body:
        if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
            defined[node.name] = node
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            for target in node.targets if isinstance(node, ast.Assign) else [node.target]:
                if isinstance(target, ast.Name):
                    defined[target.id] = node
    wanted, todo = set(), list(_RECIPES.values())
    while todo:
        name = todo.pop()
        if name in wanted or name in ("ToolchainError", "_extract"):
            continue
        wanted.add(name)
        node = defined[name]
        own = {n.arg for n in ast.walk(node) if isinstance(n, ast.arg)}  # a local may share a module name (`binary`)
        if isinstance(node, ast.FunctionDef):
            own |= {n.id for n in ast.walk(node) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)}
        todo += [n.id for n in ast.walk(node) if isinstance(n, ast.Name) and n.id in defined and n.id not in own]
    nodes = sorted({id(defined[name]): defined[name] for name in wanted}.values(), key=lambda node: node.lineno)
    parts = [ast.get_source_segment(text, node) for node in nodes]
    builds = "BUILDS = {" + ", ".join(f"{kind!r}: {name}" for kind, name in _RECIPES.items()) + "}\n"
    return {"decompdecomp_recipes.py": "\n\n\n".join([_RECIPE_STAND_INS.rstrip(), *parts, builds])}
