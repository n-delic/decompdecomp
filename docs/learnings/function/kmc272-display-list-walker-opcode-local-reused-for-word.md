---
title: An opcode-mask local the first arm sets back to the whole word keeps the arm's copy (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

An N64 display-list walker, 102 instructions, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2` (the project's profile,
unchanged). A `do { } while (*p != 0xDF000000)` over the command words: a G_DL arm (`(w0 & 0xFF000000) == 0xDE000000`:
convert the segment address in the next word, patch it when a flag asks, then jump or recurse on `w0 & 0xFF0000`), a
G_RDPHALF_1 arm (`0xE1000000`: convert, check the following command for `0x04000000`, then jump or recurse by flags) and
a callback for every other command (`p += cb(p, w0)` words, or 2). The saved best (a Haiku rewrite, 620) had every
instruction right but: the prologue's parameter copies in the other order, the G_RDPHALF_1 arm's second `p++` after the
conversion where the target has it in the conversion's branch slot, its compare's registers exchanged, and one missing
`move $v1, $a1` (a copy of `w0`) in the G_DL arm's delay slot.

The source change, and the measured result before and after (scores, the judge used):

The app's exact judge (`fast_judge.py`, then `setup.py try`), each step on the previous:
- the parameter itself as the cursor, no `p = arg0;` copy (decomp-repair `param_copy_local_elim`): 620 -> 590;
- G_RDPHALF_1 arm: `w1 = *p; <conversion>; p += 1;` as `w1 = *p++;` 590 -> 430; and the search's own constant local
  (`lc0_ = 0x04000000;` beside the first step, read in the compare) written back as the literal, 430 -> 330 (the literal
  alone, before the post-increment: 765);
- `cond = (*p & 0xFF000000) == 0x04000000; p += 2; if (cond) {..}` as the test in the `if` with `p += 2` in both arms,
  330 -> 310;
- the opcode in a local the G_DL arm sets back to the word: `op = w0 & 0xFF000000; if (op == 0xDE000000) { op = w0; ...
  if (op & 0xFF0000) ...`, 310 -> 0 (the second compare may stay `(w0 & 0xFF000000) == 0xE1000000`: also 0).

Why the last one (the `-dl -dg` dumps, `passes.py`): a plain copy `fl = w0;` in the arm is a pseudo with 4 refs over 18
insns (priority 0.44), coloured after the word (8 refs over 12, priority 2.0), so global.c's copy preference gives it the
word's `$a1` and the move vanishes. The reused local is set twice more and is coloured first; it takes `$v1` (the lowest
register free across the arm), and the copy from the word in `$a1` stays, as in the target, where the masked opcode and
the copy share `$v1`.

decomp-repair #4203: rules `read_step_postinc_fold`, `constant_local_single_use_inline`, `condition_local_step_into_arms`
and `masked_opcode_arm_word_reuse`; chained from the 590 state with a current `decomprepair` they reach the judge's 0.

Failed experiments that would otherwise be repeated:

A separate copy of the word for the flag test (`fl = w0;` at the arm's head, after the step, after the load, typed `s32`
or `u32`, tested `fl & 0xFF0000`, `(fl & 0xFF0000) != 0` or `fl & 0x00FF0000`): all 310, identical instructions. `w0`
typed `u32`: no change. In the G_RDPHALF_1 arm, `w1 = *++p; p++;` and `p += 1; w1 = *p++;` compile alike (330 with the
literal). The pinned library (v0.6.716, `prove_chain --families all`) found only `param_copy_local_elim`; a current build
(372 module families and 470 rules) had no child for any of the later steps before #4203.

What is controlled evidence and what is one function:

One function. Each step's score is a controlled variant of the previous source (only the named statements changed); the
priority explanation is read from the compiler's own allocation dump for the 310 source with the `fl` copy.
