"""The per-function judge must not mistake a reference to unwritten code for its implementation."""

import json

import pytest

from decompnet.forks import objdiff


def _instruction(text="blr", kind=None):
    return {"instruction": {"formatted": text, "size": 4}, **({"diff_kind": kind} if kind else {})}


def _function(**fields):
    return {"name": "demo_function", "kind": "SYMBOL_FUNCTION", "size": "4", "instructions": [_instruction()], **fields}


def _diff(monkeypatch, tmp_path, left, right, symbol: str | None = "demo_function"):
    data = {"left": {"symbols": [left]}, "right": {"symbols": [right] if right else []}}
    monkeypatch.setattr(objdiff, "_run", lambda *args, **kwargs: json.dumps(data))
    # No object files are needed: these tests exercise the JSON reader, not the external tool or literals.
    return objdiff.diff(None, None, symbol, cwd=tmp_path)


@pytest.mark.parametrize(
    "right",
    [
        {"name": "demo_function", "flags": {"global": True}},
        {"name": "demo_function", "flags": {"global": True}, "match_percent": 100.0},
        {"name": "demo_function", "kind": "SYMBOL_OBJECT", "size": "4"},
        _function(instructions=[]),
        _function(instructions=[], match_percent=100.0),
        None,
    ],
)
def test_an_undefined_or_empty_base_symbol_is_not_a_matched_function(monkeypatch, tmp_path, right):
    """objdiff lists an extern reference by name too, with no function kind or instructions. Without a paired
    implementation, its target instructions have no diff markers: that does not mean every instruction matches."""
    result = _diff(monkeypatch, tmp_path, _function(), right)
    assert result.match_percent is None
    assert not result.matched
    assert result.unit_scores["demo_function"] is None
    assert result.target_size == 4
    assert "blr" in result.target_asm()


def test_an_undefined_base_symbol_does_not_count_as_built_in_unit_scores(monkeypatch, tmp_path):
    result = _diff(
        monkeypatch,
        tmp_path,
        _function(match_percent=100.0),
        {"name": "demo_function", "flags": {"global": True}},
        symbol=None,
    )
    assert result.unit_scores["demo_function"] is None


@pytest.mark.parametrize("percent", [100.0, 75.0, 0.0])
def test_a_defined_functions_explicit_match_percentage_is_preserved(monkeypatch, tmp_path, percent):
    result = _diff(monkeypatch, tmp_path, _function(match_percent=percent), _function(match_percent=percent))
    assert result.match_percent == percent
    assert result.matched == (percent == 100.0)
    assert result.unit_scores["demo_function"] == percent


def test_equal_compiled_instructions_can_still_supply_a_missing_percentage(monkeypatch, tmp_path):
    result = _diff(monkeypatch, tmp_path, _function(), _function())
    assert result.match_percent == 100.0
    assert result.matched


def test_different_instructions_without_a_percentage_do_not_match(monkeypatch, tmp_path):
    result = _diff(
        monkeypatch,
        tmp_path,
        _function(instructions=[_instruction(kind="DIFF_REPLACE")]),
        _function(instructions=[_instruction("nop", "DIFF_REPLACE")]),
    )
    assert result.match_percent == 0.0
    assert not result.matched


def test_an_empty_comparison_is_not_a_match(monkeypatch, tmp_path):
    result = _diff(monkeypatch, tmp_path, _function(instructions=[]), _function(instructions=[]))
    assert result.match_percent is None
    assert not result.matched


def test_unpaired_instructions_do_not_supply_a_perfect_match(monkeypatch, tmp_path):
    result = _diff(monkeypatch, tmp_path, _function(instructions=[_instruction(), _instruction()]), _function())
    assert result.match_percent == 0.0
    assert not result.matched


def _reference(name: str, index: int) -> dict:
    return {"instruction": {"formatted": f"push {name}", "size": 5, "relocation": {"target_symbol": index}}}


@pytest.mark.parametrize("handler", ["$L278", "__ehhandler$?func_00401000@@YAXXZ"])
def test_visual_cpp_exception_labels_are_not_reported_as_renamed_references(monkeypatch, tmp_path, handler):
    """A Visual C++ function with a local object's destructor pushes its handler, a label of its own object ($L278
    in 6.0; later versions name it after the function, __ehhandler$?func_00401000@@YAXXZ, which names.py leaves as
    it is), where the delinked original names the handler's stub (_func_006450E8). objdiff counts that as a match,
    and the code links with its own handler: telling the agent to use the original's name asked for something
    impossible."""
    pushes = [_reference("_func_006450E8", 1), _reference("_func_0041B470", 2)]
    left = {"symbols": [_function(instructions=pushes, match_percent=100.0),
                        {"name": "_func_006450E8"}, {"name": "_func_0041B470"}]}
    right = {"symbols": [_function(instructions=[_reference(handler, 1), _reference("_Helper", 2)],
                                   match_percent=100.0), {"name": handler}, {"name": "_Helper"}]}
    monkeypatch.setattr(objdiff, "_run", lambda *args, **kwargs: json.dumps({"left": left, "right": right}))
    result = objdiff.diff(None, None, "demo_function", cwd=tmp_path)
    assert result.matched
    assert result.renamed == [("_func_0041B470", "_Helper")]  # a real name the game links by is still reported


@pytest.mark.parametrize("label", ["$LN4", "$L0040101B"])
def test_a_jump_tables_labels_are_not_reported_as_renamed_references(monkeypatch, tmp_path, label):
    """A switch's jump table names places in its own function: Visual C++ 2017 labels them $LN4, and a PC project's
    delinked original $L<address> (tools/delink.py), whose address can have letters in it. Both are local to the
    function and the code links with them: the judge warned on matched functions that they differ."""
    jumps = [_reference("$L0040103A", 1), _reference("_func_0041B470", 2)]
    left = {"symbols": [_function(instructions=jumps, match_percent=100.0),
                        {"name": "$L0040103A"}, {"name": "_func_0041B470"}]}
    right = {"symbols": [_function(instructions=[_reference(label, 1), _reference("_Helper", 2)],
                                   match_percent=100.0), {"name": label}, {"name": "_Helper"}]}
    monkeypatch.setattr(objdiff, "_run", lambda *args, **kwargs: json.dumps({"left": left, "right": right}))
    result = objdiff.diff(None, None, "demo_function", cwd=tmp_path)
    assert result.matched
    assert result.renamed == [("_func_0041B470", "_Helper")]  # a real name the game links by is still reported


def test_a_function_its_unit_also_calls_keeps_its_score(monkeypatch, tmp_path):
    """A PC game's delinked object lists a function a second time, as an extern, when another function of the same
    object calls it: the unit's scores took that entry, said a matched destructor wasn't in the build, and reopened
    it after its deleting destructor matched."""
    extern = {"name": "demo_function", "kind": "SYMBOL_FUNCTION", "flags": {"global": True}}
    data = {"left": {"symbols": [_function(match_percent=100.0), extern]},
            "right": {"symbols": [_function(match_percent=100.0)]}}
    monkeypatch.setattr(objdiff, "_run", lambda *args, **kwargs: json.dumps(data))
    result = objdiff.diff(None, None, None, cwd=tmp_path)
    assert result.unit_scores == {"demo_function": 100.0} and result.order == ["demo_function"]


def test_ltcg_sidecars_are_checked_only_for_units_with_functions(tmp_path, monkeypatch):
    from pathlib import Path

    cfg = {'units': [{'name': 'code', 'base_path': 'code.o'}, {'name': 'asset', 'base_path': 'asset.o'}]}
    (tmp_path / 'objdiff.json').write_text(json.dumps(cfg))
    (tmp_path / 'code.ltcg.json').write_text(json.dumps({'functions': {'demo': {'conflicts': ['bad mapping']}}}))
    (tmp_path / 'asset.ltcg.json').write_text('{}')
    measures = {'total_functions': 1, 'matched_functions': 1, 'total_code': '4', 'matched_code': '4'}
    report = {'measures': dict(measures), 'units': [
        {'name': 'code', 'measures': dict(measures), 'functions': [
            {'name': 'demo', 'size': '4', 'fuzzy_match_percent': 100.0}]},
        {'name': 'asset', 'functions': []}]}
    calls = []
    is_file = Path.is_file
    def tracked(path):
        calls.append(path)
        return is_file(path)
    monkeypatch.setattr(Path, 'is_file', tracked)
    result = objdiff.subtract_conflicts(tmp_path, report)
    assert calls == [tmp_path / 'code.ltcg.json']
    assert result['measures']['matched_functions'] == 0
    assert result['units'][0]['functions'][0]['fuzzy_match_percent'] == 99.99
