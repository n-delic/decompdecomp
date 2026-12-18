"""The Rust judge's project inputs are built once per symbol table, project and image, not on every candidate linked,
and shared by every judge in the pool, while each function still gets its own slot data."""
import os

import pytest

from decompnet.rom import desktop_judge
from decompnet.rom.desktop_judge import JudgePool, RustJudge, project_inputs
from decompnet.rom.symbols import Symbol, SymbolTable


@pytest.fixture(autouse=True)
def _empty_cache():
    desktop_judge._project_inputs.clear()
    yield
    desktop_judge._project_inputs.clear()


class _Net:
    def cfg(self, project):
        return {"rom": {"file": "game.z64"}}


class _Read:
    def __init__(self, root, slots=()):
        self.net, self.project, self.built = _Net(), {"root": str(root), "config": "{}"}, 0
        self.slots = [list(slot) for slot in slots]

    def base_inputs(self, symbols):
        self.built += 1
        return {"root": self.project["root"], "names": {n: s.address for n, s in symbols.by_name.items()}}

    def slot_images(self):
        return self.slots

    def inputs(self, symbols):
        return {**self.base_inputs(symbols), "slot_images": self.slot_images()}


def _game(tmp_path, name="game"):
    root = tmp_path / name
    root.mkdir()
    (root / "game.z64").write_bytes(b"\0" * 16)
    return root


def test_inputs_are_reused_until_the_table_or_the_image_changes(tmp_path):
    root = _game(tmp_path)
    judge, read = RustJudge(), _Read(root)
    symbols = SymbolTable([Symbol("func_80000000", 0x80000000, 16)])
    first = judge._project_inputs(read, symbols)
    assert judge._project_inputs(read, symbols) == first and read.built == 1
    symbols.add(Symbol("func_80000010", 0x80000010, 16))
    changed = judge._project_inputs(read, symbols)
    assert read.built == 2 and changed[1] != first[1]
    os.utime(root / "game.z64", ns=(1, 1))
    judge._project_inputs(read, symbols)
    assert read.built == 3
    judge._project_inputs(read, SymbolTable([Symbol("func_80000000", 0x80000000, 16)]))
    assert read.built == 4


def test_each_function_gets_its_own_slot_data(tmp_path):
    """#5890's slot data belongs to the function: a judge's cache keyed by the project gave the next function the
    banks of the one linked before it."""
    root = _game(tmp_path)
    symbols = SymbolTable([Symbol("func_80000000", 0x80000000, 16)])
    bank_a, bank_b = _Read(root, [(0x100, 0x80400000, 0x80400100)]), _Read(root, [(0x200, 0x80400000, 0x80400100)])
    inputs_a, key_a = project_inputs(bank_a, symbols)
    inputs_b, key_b = project_inputs(bank_b, symbols)
    assert inputs_a["slot_images"] == [[0x100, 0x80400000, 0x80400100]]
    assert inputs_b["slot_images"] == [[0x200, 0x80400000, 0x80400100]]
    assert key_a != key_b
    assert bank_a.built == 1 and bank_b.built == 0  # the symbol part is still built once for the project
    assert project_inputs(_Read(root, [(0x100, 0x80400000, 0x80400100)]), symbols)[1] == key_a


def test_judges_share_the_inputs_of_projects_taking_turns(tmp_path):
    """Judges are one pool for every project: with ten games running, each judge's own one-project cache missed on
    most links and rebuilt the inputs, holding the GIL in json.dumps."""
    first, second = _Read(_game(tmp_path, "one")), _Read(_game(tmp_path, "two"))
    symbols_one = SymbolTable([Symbol("func_80000000", 0x80000000, 16)])
    symbols_two = SymbolTable([Symbol("func_80001000", 0x80001000, 16)])
    judges = [RustJudge(), RustJudge()]
    for turn in range(6):
        judge = judges[turn % 2]
        judge._project_inputs(first, symbols_one)
        judge._project_inputs(second, symbols_two)
    assert first.built == 1 and second.built == 1


def test_cache_keeps_to_its_count(tmp_path, monkeypatch):
    monkeypatch.setattr(desktop_judge, "MAX_PROJECT_INPUTS", 2)
    reads = [_Read(_game(tmp_path, f"game{index}")) for index in range(3)]
    symbols = SymbolTable([Symbol("func_80000000", 0x80000000, 16)])
    for read in reads:
        project_inputs(read, symbols)
    assert len(desktop_judge._project_inputs) == 2
    project_inputs(reads[0], symbols)
    assert reads[0].built == 2  # the oldest was dropped


def test_cache_keeps_to_its_byte_budget(tmp_path, monkeypatch):
    monkeypatch.setattr(desktop_judge, "MAX_PROJECT_INPUT_BYTES", 1)
    symbols = SymbolTable([Symbol("func_80000000", 0x80000000, 16)])
    for index in range(3):
        project_inputs(_Read(_game(tmp_path, f"game{index}")), symbols)
    assert len(desktop_judge._project_inputs) == 1  # (the newest is always kept)


class _Judge:
    def __init__(self, key=None):
        self.project_key = key

    def close(self):
        pass


def test_pool_hands_out_the_judge_warm_for_the_project():
    pool = JudgePool(3, make=_Judge)
    judges = [pool.take() for _ in range(3)]
    for judge, key in zip(judges, ("one", "two", "three")):
        judge.project_key = key
        pool.give(judge)
    assert pool.take(prefer="one") is judges[0]
    pool.give(judges[0])


def test_pool_miss_takes_the_judge_idle_longest():
    """A project no judge holds takes the coldest judge, so the ones warm for other running games stay warm."""
    pool = JudgePool(3, make=_Judge)
    judges = [pool.take() for _ in range(3)]
    for judge, key in zip(judges, ("one", "two", "three")):
        judge.project_key = key
        pool.give(judge)
    assert pool.take(prefer="four") is judges[0]
    assert pool.take() is judges[2]  # without a project key, most recent first as before
