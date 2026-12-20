"""The brief's "Recorded evidence that may apply": docs/learnings entries chosen for one function by its compiler, its
code's shapes and instructions and its last diff (app/learnings_relevance.py). Agents only reached the evidence by
search_learnings, with a symptom they had to put into words."""
import shutil

import pytest

from decompnet.app import learnings_relevance as relevance
from decompnet.app import learnings_search
from decompnet.arch import get as arch_get
from decompnet.arch import mips_learning_tags

LOOP_WITH_FLOATS = """glabel func_80001000
/* 1000 80001000 00001025 */  move       $v0, $zero
.L80001004:
/* 1004 80001004 C4840000 */  lwc1       $f4, 0x0($a0)
/* 1008 80001008 46802120 */  cvt.s.w    $f4, $f4
/* 100C 8000100C 4600218D */  trunc.w.s  $f6, $f4
/* 1010 80001010 90A30000 */  lbu        $v1, 0x0($a1)
/* 1014 80001014 24420001 */  addiu      $v0, $v0, 0x1
/* 1018 80001018 2841000A */  slti       $at, $v0, 0xA
/* 101C 8000101C 1420FFF9 */  bnez       $at, .L80001004
/* 1020 80001020 00000000 */  nop
/* 1024 80001024 03E00008 */  jr         $ra
/* 1028 80001028 00000000 */  nop
"""


def entry(folder, kind, name, title, compiler, body, evidence="verified"):
    path = folder / kind / f"{name}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"---\ntitle: {title}\nkind: {kind}\ncompiler: {compiler}\nevidence: {evidence}\n"
                    f"date: 2026-12-20\n---\n\n{body}\n")


@pytest.fixture
def root(tmp_path):
    (tmp_path / "tools").mkdir()
    shutil.copy(learnings_search.repository() / "tools" / "learnings.py", tmp_path / "tools" / "learnings.py")
    folder = tmp_path / "docs" / "learnings"
    entry(folder, "finding", "loop-float-truncation", "a loop's float truncation keeps its u8 counter",
          "KMC GCC 2.7.2 -G0 -mips3 -O2",
          "A 40-instruction loop that converts each value (`cvt.s.w`, `trunc.w.s`) into a u8 field.\n\n"
          "Writing the conversion as `(u8)(s32)x` instead of `(u8)x` made it exact (120 -> 0).")
    entry(folder, "finding", "ido-loop-float-truncation", "IDO: a loop's float truncation",
          "ido-7.1 -O2 -mips2", "The same loop with `trunc.w.s` and a u8 field under IDO: 80 -> 0.")
    entry(folder, "function", "register-swap-in-a-loop", "a loop whose saved registers swap",
          "sn-n64-272-0001 -G0 -mips3 -O2",
          "A loop with a register swap of $s0/$s1: declaring the counter first fixed the allocation (60 -> 0).")
    entry(folder, "experiment", "leaf-only", "a leaf", "KMC GCC 2.7.2 -O2", "A leaf function and nothing else.")
    for number in range(30):  # ordinary entries, so the shapes above are rare among them
        entry(folder, "function", f"other-{number}", f"another case {number}", "KMC GCC 2.7.2 -O2",
              "Nothing in common with the function; a store moved before the call.")
    return tmp_path


def test_compiler_lines_are_read_as_vendor_version_and_level():
    assert relevance.family("KMC GCC 2.7.2 -G0 -mips3 -O2") == ("kmc", "2.7.2", "O2")
    assert relevance.family("gcc-2.7.2-kmc -G0 -mips3 -O1") == ("kmc", "2.7.2", "O1")
    assert relevance.family("sn-n64-281 -G0 -mips3 -O2") == ("sn", "2.8.1", "O2")
    assert relevance.family("SN64 GCC 2.7.2 build 0001") == ("sn", "2.7.2", None)
    assert relevance.family("ido-5.3 -O2 -mips2 -G 0")[:2] == ("ido", "5.3")
    assert relevance.family("old_agbcc -mthumb-interwork -O2") == ("agbcc", None, "O2")
    assert relevance.family("?") == (None, None, None)


def test_evidence_for_another_compiler_never_applies():
    kmc = relevance.family("gcc-2.7.2-kmc -O2")
    assert relevance.compatibility(kmc, relevance.family("KMC GCC 2.7.2 -O2")) == 1.0
    assert relevance.compatibility(kmc, relevance.family("ido-7.1 -O2")) == 0.0
    assert 0 < relevance.compatibility(kmc, relevance.family("SN GCC 2.7.2 -O2")) < 1.0  # one GCC underneath
    assert relevance.compatibility(kmc, relevance.family("KMC GCC 2.7.2 -O1")) == 0.5
    assert relevance.compatibility(relevance.family("ido-5.3"), relevance.family("ido-7.1")) < 1.0


def test_mips_shapes_and_notable_instructions():
    shapes = mips_learning_tags.read(LOOP_WITH_FLOATS, "func_80001000")
    assert {"loop", "float", "float conversion", "narrow", "leaf"} <= set(shapes)
    assert "`trunc.w.s`" in shapes and "`cvt.s.w`" in shapes
    assert not {"`jr`", "`nop`", "`lbu`", "`addiu`"} & set(shapes)  # everyday instructions say nothing
    switch = "jr $t7\nnop\n"
    assert "switch" in mips_learning_tags.read(switch)
    copy = "lw $t0, 0($a0)\nlw $t1, 4($a0)\nlw $t2, 8($a0)\nlw $t3, 12($a0)\nsw $t0, 0($a1)\njal f\nnop\n"
    assert "copy" in mips_learning_tags.read(copy) and "leaf" not in mips_learning_tags.read(copy)
    assert arch_get("mips").learning_tags is mips_learning_tags.read


def test_a_function_is_shown_the_entry_for_its_compiler_and_code(root):
    shapes = mips_learning_tags.read(LOOP_WITH_FLOATS, "func_80001000")
    lines = relevance.lines("gcc-2.7.2-kmc -G0 -mips3 -O2", LOOP_WITH_FLOATS, shapes, root=root)
    text = "\n".join(lines)
    assert "Recorded evidence that may apply" in text
    assert "a loop's float truncation keeps its u8 counter" in text and "entry loop-float-truncation" in text
    assert "`trunc.w.s`" in text and "120 -> 0" in text  # why it fits, and the paragraph that says what changed
    assert "IDO" not in text  # another compiler's evidence
    assert "a leaf" not in text.split("\n- ")[1:]  # one shape alone is no reason


def test_the_last_diff_brings_its_evidence_forward(root):
    shapes = mips_learning_tags.read(LOOP_WITH_FLOATS, "func_80001000")
    before = relevance.rank(relevance.index(root), "gcc-2.7.2-kmc -O2", LOOP_WITH_FLOATS, shapes)
    after = relevance.rank(relevance.index(root), "gcc-2.7.2-kmc -O2", LOOP_WITH_FLOATS, shapes, "register")
    names = [hit["entry"]["name"] for hit in after]
    assert "register-swap-in-a-loop" in names
    assert "register-swap-in-a-loop" not in [hit["entry"]["name"] for hit in before]
    assert any("your last diff: register" in hit["why"] for hit in after)


def test_nothing_fits_nothing_is_shown(root):
    assert relevance.lines("gcc-2.7.2-kmc -O2", "jr $ra\nnop\n", {"leaf": ["leaf"]}, root=root) == []
    assert relevance.lines("mwcc 2.0 -O4", LOOP_WITH_FLOATS, {"loop": ["loop"]}, root=root) == []
    assert relevance.index(root / "nowhere") is None


def test_a_processor_without_a_reader_is_matched_by_its_rarest_instructions(root):
    lines = relevance.lines("KMC GCC 2.7.2 -O2", LOOP_WITH_FLOATS, None, root=root)
    assert "entry loop-float-truncation" in "\n".join(lines)


def test_an_entry_is_read_whole_by_its_name(root):
    text = learnings_search.search("loop-float-truncation", root=root)
    assert text.startswith("a loop's float truncation keeps its u8 counter")
    assert "docs/learnings/finding/loop-float-truncation.md" in text and "120 -> 0" in text
    assert "120 -> 0" in learnings_search.search("loop-float-truncation.md", root=root)
    assert "fix:" in learnings_search.search("float truncation", root=root)  # a symptom is still searched


def test_the_index_is_read_again_when_an_entry_is_added(root):
    first = relevance.index(root)
    assert relevance.index(root) is first
    entry(root / "docs" / "learnings", "finding", "new-one", "a new entry", "KMC GCC 2.7.2", "Text.")
    again = relevance.index(root)
    assert again is not first and any(e["name"] == "new-one" for e in again.entries)


def test_this_checkouts_entries_parse_and_rank_quickly():
    idx = relevance.index()
    assert idx is not None and len(idx.entries) > 100
    shapes = mips_learning_tags.read(LOOP_WITH_FLOATS, "func_80001000")
    assert relevance.rank(idx, "gcc-2.7.2-kmc -G0 -mips3 -O2", LOOP_WITH_FLOATS, shapes)  # something applies
