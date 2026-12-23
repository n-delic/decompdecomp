---
title: float compare sides order
kind: finding
compiler: KMC gcc 2.7.2 -O2 -g (MIPS)
evidence: observation
date: 2026-12-06
---

What the function (or case) looked like and the exact compiler and flags:

The source change, and the measured result before and after (scores, the judge used):

Failed experiments that would otherwise be repeated:

What is controlled evidence and what is one function:

A MIPS N64 function with several float compares joined by `&&`, built by KMC gcc 2.7.2 with
`-G0 -mips3 -mgp32 -mfp32 -O2 -g`. The matched neighbours all use `-g`; the function's own profile lacked it.

Writing `!((t2 + t1) < (x - t0))` as `!((x - t0) > (t2 + t1))` (same meaning) changed which float register each side
got, because gcc 2.7 creates the pseudos in source order: 450 -> 415 under `-g` in the judge. The operand order of
`c.lt.s` follows. A rewrite that only mirrors the operator (what `float_compare_operand_flip` does) changes meaning and
did not help. The `float_compare_sides_swap` family (decomp-repair 0.6.753) does the meaning-preserving swap for
parenthesized sides without side effects.

The same function: a `for (rec = base, i = 0; i < 10; rec++, i++)` over struct fields lets loop.c make the giv pointer
itself, and the step order `rec++, i++` places its increments (180 -> 120); a switch's case blocks follow source order of
the cases. prove_chain from the m2c draft (6305) with every family stopped at 5200, so these steps were by hand.
Still open at 120: sched2 hoists the `lui/addiu` of a function address into the load-latency gap after `lw`, where the
target keeps it after the next `lhu`; statement order, extern types, locals, volatile and -g variants did not move it.

One function; the swap's effect is observed, not a controlled regression test beyond the library's unit tests.

A second function (216 instructions, a two-direction slide with a clamped step), same compiler, matched by the judge:
the profile lacked `-g` (saved C 1400; 470 with `-g` alone), and one `float_compare_sides_swap` step under `-g` took
the saved C from 470 to 0 in `prove_chain.py`. The sides that decided it were written in the order the target loads
them: `y >= limit`, not `limit <= y`. Without the `-g` profile the library's children never reach it.
