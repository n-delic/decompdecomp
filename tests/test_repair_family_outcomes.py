"""tools/repair_family_outcomes.py: what each repair family earned, exported for the repair library from a data home."""
import importlib.util
import json
import sqlite3
from pathlib import Path

import pytest

from decompnet.app import adaptive_repairs

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("repair_family_outcomes_tool", ROOT / "tools" / "repair_family_outcomes.py")
outcomes = importlib.util.module_from_spec(spec)
spec.loader.exec_module(outcomes)


def _home(tmp_path, rows, setups=(("p1", "mips:big"), ("p2", "mips:little"))):
    base = tmp_path / ".decomp"
    base.mkdir()
    with sqlite3.connect(base / "decomp.db") as db:
        db.execute(adaptive_repairs.SCHEMA)   # the app's own tables, so a changed column breaks this test first
        db.execute(adaptive_repairs.SETUPS)
        db.execute("CREATE TABLE repair_policy_coverage(origin TEXT PRIMARY KEY, first_at REAL NOT NULL,last_at REAL NOT NULL,"
                   "attempted INTEGER NOT NULL,improved INTEGER NOT NULL,matched INTEGER NOT NULL,elapsed_ms INTEGER NOT NULL)")
        db.executemany("INSERT INTO repair_policy VALUES(?,?,?,?,?,?,?,?)", rows)
        db.executemany("INSERT INTO repair_policy_setups VALUES(?,?)", setups)
        db.execute("INSERT INTO repair_policy_coverage VALUES('deep permuter',1766000000,1766300000,50,5,1,900)")
    return tmp_path


ROWS = [
    # profile, focus, family, attempted, improved, matched, failed, elapsed_ms
    ("p1", "control", "abs_idiom", 10, 3, 1, 2, 500),
    ("p2", "stack", "abs_idiom", 5, 0, 0, 0, 100),
    ("p1", "control@call+field", "abs_idiom", 10, 3, 1, 2, 500),   # the same trials under their shape: not counted twice
    ("p1", "", "dead_family", 40, 0, 0, 4, 900),
    ("p3", "stack", "few_trials", 3, 0, 0, 0, 30),                 # a setup nobody noted the processor of
    ("p1", "control", "pair_only+dead_family", 6, 2, 1, 0, 60),
    ("p1", "control", "nudged", 50, 4, 0, 0, 700),
]


def test_one_row_per_family_with_its_own_and_combined_counts(tmp_path):
    result = outcomes.report(_home(tmp_path, ROWS))
    rows = {row["family"]: row for row in result["families"]}
    assert set(rows) == {"abs_idiom", "dead_family", "few_trials", "pair_only", "nudged"}
    idiom = rows["abs_idiom"]
    assert [idiom[column] for column in outcomes.COUNTS] == [15, 3, 1, 2, 600]
    assert idiom["setups"] == 2
    assert idiom["processors"] == {"mips:big": {"attempted": 10, "improved": 3, "matched": 1},
                                   "mips:little": {"attempted": 5, "improved": 0, "matched": 0}}
    assert set(idiom["kinds"]) == {"control", "stack"}
    assert rows["dead_family"]["kinds"] == {"unclassified": {"attempted": 40, "improved": 0, "matched": 0}}
    assert rows["few_trials"]["processors"] == {"unknown": {"attempted": 3, "improved": 0, "matched": 0}}
    # a combination's trials stay apart from each part's own, and a part only ever tried in one still has a row
    assert rows["dead_family"]["combined"] == {"attempted": 6, "improved": 2, "matched": 1}
    assert rows["pair_only"]["attempted"] == 0 and rows["pair_only"]["combined"]["matched"] == 1
    assert [row["family"] for row in result["families"]][:2] == ["nudged", "dead_family"]   # most trials first


def test_verdicts_separate_too_few_trials_from_measured_misses(tmp_path):
    result = outcomes.report(_home(tmp_path, [*ROWS, ("p1", "stack", "tried_enough", outcomes.MIN_TRIALS, 0, 0, 0, 10)]))
    verdicts = {row["family"]: row["verdict"] for row in result["families"]}
    assert verdicts == {"abs_idiom": "matched", "dead_family": "matched", "pair_only": "matched", "nudged": "improved",
                        "few_trials": "sparse", "tried_enough": "never_improved"}
    assert result["totals"]["verdicts"] == {"matched": 3, "improved": 1, "sparse": 1, "never_improved": 1}
    assert result["totals"]["families"] == 6 and result["totals"]["attempted"] == 15 + 40 + 3 + 50 + outcomes.MIN_TRIALS
    assert outcomes.MIN_TRIALS == adaptive_repairs.MIN_TRIALS


def test_filters_keep_the_totals_of_the_whole_home(tmp_path):
    home = _home(tmp_path, ROWS)
    result = outcomes.report(home, min_attempted=40)
    assert [row["family"] for row in result["families"]] == ["nudged", "dead_family"]
    assert result["totals"]["families"] == 5
    assert [row["family"] for row in outcomes.report(home, only="sparse")["families"]] == ["few_trials"]


def test_nothing_identifies_a_setup_or_a_game(tmp_path):
    text = json.dumps(outcomes.report(_home(tmp_path, ROWS)))
    assert '"p1"' not in text and '"p2"' not in text and '"p3"' not in text
    assert json.loads(text)["sources"] == [{"origin": "deep permuter", "first": "2025-12-17", "last": "2025-12-21",
                                            "attempted": 50, "improved": 5, "matched": 1}]


def test_files_and_a_home_without_counts(tmp_path, capsys):
    home = _home(tmp_path, ROWS)
    out = tmp_path / "families.tsv"
    outcomes.main(["--home", str(home), "--tsv", "--output", str(out)])
    lines = out.read_text().splitlines()
    assert lines[0].split("\t")[:3] == ["family", "verdict", "attempted"]
    assert "abs_idiom\tmatched\t15\t3\t1\t2\t600\t2\t0\t0\t0" in lines
    assert "5 of 5 families" in capsys.readouterr().err
    outcomes.main(["--home", str(home)])
    assert json.loads(capsys.readouterr().out)["format"] == outcomes.FORMAT

    empty = tmp_path / "empty"
    (empty / ".decomp").mkdir(parents=True)
    sqlite3.connect(empty / ".decomp" / "decomp.db").close()
    assert outcomes.report(empty)["families"] == []
    with pytest.raises(SystemExit, match="--home"):
        outcomes.report(tmp_path / "nowhere")
