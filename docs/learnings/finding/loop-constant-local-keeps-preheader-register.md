---
title: A character constant a nested loop compares with, set in a local before the loop, keeps the loop's preheader register
kind: finding
compiler: SN64 GCC 2.8.1 -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: controlled
date: 2026-12-09
---

What the function (or case) looked like and the exact compiler and flags:

A 690-instruction N64 scanf worker (one big `while (*format)` loop with a `switch` on the conversion), SN64 GCC 2.8.1
`-G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64`. Two inner loops compare with character literals: the
scan-set parser (`']'`, in its test and in its range check) and the float reader's do-loop (`'.'`). The target loads
`']'` once into `a1` in the scan-set loop's preheader, between the entry test and the loop's top label, and compares
`'.'` in `a3` (a reload register). Our build left both literals as plain compares.

Why: loop.c moves a literal's load out of the inner loop, then judges the move again for the loop around it, where the
register's lifetime now counts as the whole inner loop (`REGNO_FIRST_UID`/`LAST_UID` are widened to the loop's start
and end after the first move). With the big format loop around it, `threshold * savings * lifetime >= 2 * insn_count`
held, so the constant went to the function's entry, got no register, and reload put it back before each compare
(`li a3, 0x5d` twice). With nothing left between the loop's entry test (the copy jump.c made) and the loop's top,
jump2 cross-jumped that test into the loop's bottom test, so the loop was entered with `j` to the bottom. For `'.'`
(life 1, not moved at all) local-alloc gave it `v0`; the target's `a3` is the reload register of a moved constant.

The source change, and the measured result before and after (scores, the judge used):

The literal held in a local set just before the loop, in a block around it:
`{ u8 close = ']'; while (((conversion = *(format++)) != 0) && (conversion != close)) { ... (*format != close) ... } }`
1175 -> 335 (app judge, fast_judge), `s32` local 605. The same for the float loop's `'.'` (`u8` or `s32`) 335 -> 120.
The local is a user variable set once, outside the inner loop: the outer loop sees a short lifetime and leaves it,
so the preheader loads it into a register once (and for `'.'`, it is a constant-equivalent reloaded into `a3`).
decomp-repair's `loop_char_compare_local` (RetroReversing/decomp-repair#2836) writes this rewrite for every literal compared in a loop that sits in
another loop; it reproduced both steps.

Failed experiments that would otherwise be repeated:

- Rewriting the scan-set loop's shape alone (`c = *f++; while (c != 0 && c != ']') { ...; c = *f++; }`, or
  `while ((c = *f++) != 0) { if (c == ']') break; ... }`): 995 at best, the constant still reloaded.
- Casting the compared value (`(u8) ch == '.'`, `(s8) ch`), swapping the operands, or storing `'.'` instead of `ch`:
  no change or worse.

What is controlled evidence and what is one function:

One function, two loops, both measured with the app's judge; the mechanism read from the RTL dumps
(`.loop`: "halved since already moved ... moved to" for the constant in the outer loop) and gcc-2.8.1's loop.c.
