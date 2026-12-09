---
title: split increment raises allocation priority
kind: finding
compiler: sn-n64-281 (GCC 2.8.1) -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: observation
date: 2026-12-09
---

What the function (or case) looked like and the exact compiler and flags:

An N64 trail drawer of 942 instructions, built with sn-n64-281 and the flags above (no per-function profile change).
It has four vertex loops inside a pass loop. Once the loop shapes matched, the only differences left were
callee-saved register swaps:
- the pass counter `i` (s1 in the target) against the object pointer (s2);
- the vertex count (s3) against the vertex base (s4);
- two float temporaries, f0 and f1, in one subtraction.

The source change, and the measured result before and after (scores, the judge used):

- Global alloc orders pseudos by `floor_log2(refs) * refs / live`. flow.c counts REG_N_REFS for every statement
  before combine folds two constant steps into one `addiu`. So `count += 8;` written as `count += 4; count += 4;`
  emits the same instruction but gives the register one more set and one more use.
  - Loop 1: `count += 4; count += 4;` lifted count from 15 to 16 refs, above the vertex base.
  - Loop 1: `i += 2; i--;` in place of `i++` lifted i from 15 to 16 refs at 338 live, priority 0.201 against the
    object pointer's 0.142.
  - Joining two steps (`count += 8`) lowers priority the same way.
  - Corrected fast_judge score: 345 → 265 → 0. The app judged the result byte-identical.
- A `do { ... } while (0)` wrapper around a goto loop adds a loop depth. flow.c then weights every ref inside it twice,
  including the `base.y = end.y - start.y` temporaries.
  - With the doubled weight, a scheduler filler placed between the `sub.s` and its store broke local-alloc's tie.
    The dying operand's combined quantity lost f0 to the other load.
  - Removing the wrapper (and getting the counters' priority from split steps instead) fixed the float swap.
- The order of hoisted movables follows their first set in the innermost loop that hoists them. In the last loop,
  computing the color constant before the texture pointer moved `lui/ori` of the color ahead of the hoisted
  `%hi` copy in the outer preheader, as in the target.
- decomp-repair's `increment_ref_split` family (RetroReversing/decomp-repair#2827) proposes the splits and joins. Two
  of its steps, starting from the pre-fix source, reproduce the matched source byte for byte.

Failed experiments that would otherwise be repeated:

- None of these changed REG_N_REFS for the pass counter:
  - `if (++i < 31) goto loop1;`
  - a repeated `i = 0;` (cse deletes it)
  - `count = i;` (cse folds it to the constant)
- 100+ orderings of the statements before loop 1 (`i = 0`, `count = 0`, `width`, `v`, the three `base` lines) never
  fixed the f0/f1 swap while the wrapper was there. The scheduler always fills the `sub.s` stall with one of the four
  independent moves.
- Making loops 1 and 3 real `do`/`while` loops eliminated the count biv and reduced extra givs: worse.

What is controlled evidence and what is one function:

One function. The priority formula and the per-statement ref counting are read from GCC 2.8.1's global.c and flow.c
and confirmed with passes.py's allocation dump before and after each change. The local-alloc tie is reasoned
from local-alloc.c's `QTY_CMP_PRI` (lifetimes in half-insn units) and fits every variant tried. It is not a separate
controlled test.
