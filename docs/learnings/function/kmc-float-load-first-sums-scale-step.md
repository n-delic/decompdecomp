---
title: kmc float load first sums scale step
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:
A 230-instruction spline sampler in an N64 racing game (KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2). It reads two
0x84-byte track records, takes two lerped slopes `a` and `b = -(...)`, and builds a cubic
`e = (t^3 (a + b) - t^2 (2a + b) + t a) * len`, which a later loop subtracts from a vector. After `arm_private_rename`
(the then-arm's `t` made private: 60 -> 45), only register rows were left. The fs2 sum's `add.s` operands were exchanged,
and the a/b block had every float register one round off (the target's `add.s $fD, $fRead, $fProd`).

The source change, and the measured result before and after (scores, the judge used):
Four edits, all at once (the app's judge, fast_judge.py, then compile_and_diff):
`fs2 = (x * (c - b)) + p[0x58];` written `fs2 = p[0x58] + (x * (c - b));`; `a = ((to - from) * t) + from;` written
`a = from + ((to - from) * t);`; `b = -(((to - from) * t) + from);` written `b = -(from + ((to - from) * t));`; and
`e = (poly) * len;` written `e = (poly); e *= len;`. Together 45 -> 0. Alone: the fs2 sum 50, `a` 95, `b` 100, the
step 45; the three sums without the step 95, the a/b sums with the step 5.
Why (local-alloc.c, block_alloc/combine_regs and qty_compare_1, checked by replaying the `.lreg` dump): an insn's
output is tied to its first operand that dies there, so read-first sums put each read in its result's quantity. The
cubic's product chain (`t*t2`, `* (a + b)`, `- t2*(2a + b)`, `+ t*a`) ends in `e` when `e` is set once, and that gives
it priority 1.0, above the read quantities (0.94, 0.80), so it takes `$f2` first. With `e *= len`, `e` is set twice and
stays global, so the chain loses that member (priority 0.6) and is coloured last, which gives the target's registers.
decomp-repair rule `float_load_first_sums_scale_step` (#4043) offers the four as one child.

Failed experiments that would otherwise be repeated:
None of these moved the a/b block: all orders of the a, b and t2 statements and of the cubic's terms held in named
temporaries (sched1 normalises them and compiles them identically), a scalar `lerpf` inline helper (it loads the
`from` field first: 65 to 125), a Hermite inline helper (no change), moving `* len` into the loop (loop.c hoists it
and `e` becomes block-local: no change), and `do { } while (0)` around the a, b, t2 or e statements (430 and up,
because the fences split sched1's block).

What is controlled evidence and what is one function:
One function, matched in the app. The tie and priority reasoning is GCC 2.7.2's local-alloc.c, checked against our
compile's dump, not the target's (which cannot be dumped).
