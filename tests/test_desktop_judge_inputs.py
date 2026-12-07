"""The Rust judge's project inputs are built once per symbol table, project and image, not on every candidate linked."""
import os

from decompnet.rom.desktop_judge import RustJudge
from decompnet.rom.symbols import Symbol, SymbolTable


class _Net:
    def cfg(self, project):
        return {"rom": {"file": "game.z64"}}


class _Read:
    def __init__(self, root):
        self.net, self.project, self.built = _Net(), {"root": str(root), "config": "{}"}, 0

    def inputs(self, symbols):
        self.built += 1
        return {"root": self.project["root"], "names": {n: s.address for n, s in symbols.by_name.items()}}


def test_inputs_are_reused_until_the_table_or_the_image_changes(tmp_path):
    image = tmp_path / "game.z64"
    image.write_bytes(b"\0" * 16)
    judge, read = RustJudge(), _Read(tmp_path)
    symbols = SymbolTable([Symbol("func_80000000", 0x80000000, 16)])
    first = judge._project_inputs(read, symbols)
    assert judge._project_inputs(read, symbols) == first and read.built == 1
    symbols.add(Symbol("func_80000010", 0x80000010, 16))
    changed = judge._project_inputs(read, symbols)
    assert read.built == 2 and changed[1] != first[1]
    os.utime(image, ns=(1, 1))
    judge._project_inputs(read, symbols)
    assert read.built == 3
    judge._project_inputs(read, SymbolTable([Symbol("func_80000000", 0x80000000, 16)]))
    assert read.built == 4
