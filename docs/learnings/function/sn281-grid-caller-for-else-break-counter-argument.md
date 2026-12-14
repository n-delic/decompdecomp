---
title: SN 2.8.1 grid caller: the counter argument, then a for(;;) loop whose exit is the else
kind: function
compiler: sn-n64-281 -G0 -mips3 -O2
evidence: verified
date: 2026-12-14
---

What the function (or case) looked like and the exact compiler and flags:

A 60-instruction initialiser in an N64 bowling game: thirteen halfword/word stores to one record, then a 2 x 160
grid of calls `f(obj, i, j, 0)` with `s16` counters. The function was profiled KMC GCC 2.7.2 (`-G0 -mips3 -mgp32
-mfp32 -O2`) like its range, but was built by SN GCC 2.8.1 (`sn-n64-281 -G0 -mips3 -O2`). The tell: the target writes
`addu $a2,$a2,$v1` for `arg2 + 0x80` while `0x80` sits in `$v1` for a later `0x80 - arg3`; KMC folds that into
`addiu $a2,$a2,0x80` whatever the spelling (a `c = 0x80` local, `0x80 + arg2`: all fold), SN keeps the register.
The target's outer loop keeps its test at the top with a `j` back to it, and its inner loop is a bottom-tested
`do`/`while` with the counter's `sll` in the branch's delay slot.

The source change, and the measured result before and after (scores, the judge used):

`fast_judge.py` (the app's judge):
- Saved best, KMC: 435. The same source under SN: 235. It passed `__repair_entry_var_a2`, an entry copy a search
  wrote above `var_a2 = 0;`, so the call read a local nothing had set: an unfaithful program no family repaired
  (prove_chain stalled at 235 with 400 children judged).
- Plain C, struct record, nested `for` loops: KMC 1330, SN 1030.
- `L: j = 0; if (i < 2) { do { f(p, i, j, 0); j++; } while (j < 0xA0); i++; goto L; }`: KMC 340, SN 105 (only
  `arg0` in `$s1` where the target has `$s2`).
- `for (i = 0; ; i++) { j = 0; if (i < 2) { do { ... } while (j < 0xA0); } else break; }`: SN **0**. The `for`
  gives the outer loop loop notes, so the `i << 16` copy kept across the inner loop outweighs `arg0` and takes
  `$s1`. Matched in the app through a `compiler_experiments` trial and `suggest` (per-function profile now
  `sn-n64-281 -G0 -mips3 -O2`).
- From the saved best, the library already chains to 0 once the argument is the counter: `guarded_goto_loop`
  (568 -> 120), the parameter copy `arg0 = arg0_in` dropped (105), `loop_else_break_arms` (0). decomp-repair
  `entry_copy_counter_argument` writes the counter argument (an uninitialised `__repair_entry_V` read whose `V` m2c
  set to `counter << 0x10`) and offers that whole chain as one child: 235 -> 0 from the exact saved best.

Failed experiments that would otherwise be repeated:

- Any spelling of the `0x80` sums under KMC (literal, `s32`/`s16` constant local, operands swapped): KMC always
  folds `arg2 + 0x80` to `addiu`. Change the compiler, not the C.
- Declaring the counters in another order, `register`, a fresh `arg0` local copy, `arg0 = arg0;` after the call:
  105/155 under SN. Only the loop form moved the `$s1`/`$s2` pair.

What is controlled evidence and what is one function:

One function. The KMC-versus-SN fold of a constant still live in a register is a compiler difference seen here
only; the `for (;;) ... else break` loop-note effect on allocation matches `loop_else_break`'s other cases.
