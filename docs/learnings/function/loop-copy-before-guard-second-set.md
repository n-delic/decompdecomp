---
title: loop copy before guard second set
kind: function
compiler: SN GCC 2.7.2 (sn-n64-272-0001) -G0 -mips3 -O2
evidence: observation
date: 2026-12-11
---

What the function looked like and the exact compiler and flags:
A 524-instruction primitive-list walker (N64, SN GCC 2.7.2, `-G0 -mips3 -O2 -mgas -meb -mhard-float`): a `while (p->code != 0)`
loop over 0x30-byte records with `if ((p->code & 0x7C) == 0x3C) { Prim *q = p; ... q->page ... p++; }`. The saved best
scored 60 with two "reordered" rows only: the target's `move $s3,$s1` sat in the delay slot of the guard's `bne`, ours
came after the first call (`jal`), where sched1 puts an insn with no user in its block.

The source change, and the measured result before and after (scores, the judge used):
Declare `q` at the top, write `q = p;` before the `if`, and write `q = p;` again after the arm's `p++;`: 60 -> 0 (the
app's judge, `setup.py try`). The second set is dead (flow deletes it); it exists only so loop.c counts `q` as set
twice. `q = 0;` or `q++;` after the step gave 0 as well. Library family: `loop_copy_second_set` (decomp-repair).

Why (loop.c, hypothesis from the dumps): a copy `q = p;` made once per iteration of a loop is a general induction
variable of the biv `p`; loop.c reduces `q->page` (`q + 0x2f`) to an offset off the reduced pointer (`lbu 0x2c($s0)`)
and the copy disappears (score 335, the copy `q = p;` before the `if` alone). With `n_times_set > 1` it stays a
register. Made inside the arm it stays too (the original 60), but then sched1 emits it after the call.

Failed experiments that would otherwise be repeated:
`q = p;` before the `if` only: 335 (the giv reduction). The same with `q->code` in the test: 335. All 1823
prove_chain children of the first 400 judged: none under 60 (no family offered this move). The copy dead-set before the
`if` plus the one in the arm (`q = p; if (..) { q = p; ...`): 60 (flow deletes the first one before sched1).

What is controlled evidence and what is one function:
One function; the 335 / 60 / 0 scores are the app's judge. The giv explanation is read from the `.cse` / `.loop` dumps
(the `0x2f` offset is gone after loop), not from loop.c's source.
