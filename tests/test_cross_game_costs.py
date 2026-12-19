"""The cross-game twins job's two largest costs, made cheap without changing what it finds: the donors' order scores
(imported_similarity._rank_pair) and the donors' include paths (donor_sources._resolve)."""
import random
from difflib import SequenceMatcher

from decompnet.app import donor_sources, imported_similarity
from decompnet.app.imported_similarity import MIN_ORDER_WITH_OPERANDS, _rank_pair


def full(ops, words, donor_ops, donor_words):
    matcher = SequenceMatcher(None, ops, donor_ops, autojunk=False)
    order = matcher.ratio()
    equal = sum(words[run.a + i] == donor_words[run.b + i]
                for run in matcher.get_matching_blocks() for i in range(run.size))
    return order, 2 * equal / (len(words) + len(donor_words))


def test_a_donor_is_ranked_as_before_wherever_either_list_could_keep_it():
    rng = random.Random(7)
    mnemonics = ["addiu", "lw", "sw", "jal", "nop", "beq", "or", "sll", "lui", "jr"]
    skipped = 0
    for _ in range(400):
        ops = tuple(rng.choice(mnemonics) for _ in range(rng.randint(8, 80)))
        donor = list(ops)
        for _ in range(rng.randint(0, len(ops))):  # (from a near twin to a stranger)
            donor[rng.randrange(len(donor))] = rng.choice(mnemonics)
        donor = tuple(donor[:rng.randint(len(donor) * 3 // 4, len(donor))])
        words = tuple(bytes([rng.randrange(4)]) for _ in ops)
        donor_words = tuple(bytes([rng.randrange(4)]) for _ in donor)
        got, want = _rank_pair(ops, words, donor, donor_words), full(ops, words, donor, donor_words)
        if want[0] >= MIN_ORDER_WITH_OPERANDS:
            assert got == want
        else:
            assert got[0] < MIN_ORDER_WITH_OPERANDS
            skipped += got == (0.0, 0.0)
    assert skipped  # (the bound did spare some full ratios)


def test_unrelated_donors_skip_the_full_ratio(monkeypatch):
    calls = []
    real = SequenceMatcher.ratio
    monkeypatch.setattr(imported_similarity.SequenceMatcher, "ratio", lambda self: calls.append(1) or real(self))
    ops, other = ("lw",) * 40, ("jal",) * 40
    words = tuple(b"x" for _ in ops)
    assert _rank_pair(ops, words, other, words) == (0.0, 0.0) and calls == []


def test_include_paths_are_resolved_once_while_fresh(tmp_path, monkeypatch):
    (tmp_path / "a.h").write_text("int a;\n")
    resolved = []
    real = type(tmp_path).resolve
    monkeypatch.setattr(type(tmp_path), "resolve", lambda self, *a, **k: resolved.append(self) or real(self, *a, **k))
    first = donor_sources._resolve(tmp_path / "a.h")
    assert donor_sources._resolve(tmp_path / "a.h") == first and len(resolved) == 1
    monkeypatch.setattr(donor_sources, "RESOLVED_SECONDS", 0.0)  # (an old answer is asked again)
    assert donor_sources._resolve(tmp_path / "a.h") == first and len(resolved) == 2
