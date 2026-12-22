---
title: m2c's nested pointer walk over one record is for/for with the table a record member read [j][i] (KMC GCC 2.7.2)
kind: function
compiler: KMC GCC 2.7.2 (gcc-2.7.2-kmc), -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function looked like: a 101-instruction N64 car update (KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2`, the
project's own profile) that, after five calls and a state flag, tracks a running maximum and minimum of a record's
three-float vector and of each column of a 4x3 float table in the same record. The target keeps two outer givs (a
pointer into the record stepped by 4, bounded by `addiu $t1, $s0, 0xc` hoisted out of the loop, and a byte offset stepped
by 4), copies both before the inner loop (`move $a3, $t0; move $v1, $a0`), and walks the table with a row pointer
stepped by 0xC whose element address is `addiu $v0, $a1, 0xb8; addu $v0, $a3, $v0` (the member offset not folded into
the load). m2c wrote all of that back as the givs: goto loops over `var_a0 += 4`, `var_t0 += 4`, `var_a1 += 0xC`.

The source change, and the measured result (fast_judge, then the app's compile_and_diff): the loop block as the indexed
loops it came from, with the table a record member:
`for (i = 0; i < 3; i++) { if (v[i] > max[i]) max[i] = v[i]; if (v[i] < min[i]) min[i] = v[i];
for (j = 0; j < 4; j++) { if (r->w[j][i] > hi[i]) hi[i] = r->w[j][i]; if (r->w[j][i] < lo[i]) lo[i] = r->w[j][i]; } }`
with `f32 w[4][3]` a member at 0xB8. 370 -> 0, rewriting only the loop block of the saved best (the per-axis arrays may
stay raw casts, `((f32 *)((s8 *)p + 0x158))[i]`); a fully typed record is exact too. The trip count 3 is the pointer
bound `arg0 + 0xC` over the step 4; the row width 3 is the row step 0xC over 4.

Failed experiments that would otherwise be repeated: the same loops with the table flat, `((f32 *)(p + 0xB8))[j * 3 +
i]` (1,240); as `((f32 (*)[3])((s8 *)p + 0xB8))[j][i]` (405: GCC folds 0xB8 into the load's offset and loses the
`addiu`); with m2c's comparison sides, `max < v` instead of `v > max` (40: the two loads come out the other way round;
decomp-repair `comparison_sides` closes it in two steps when the operands are typed members, but makes no child for
`((T *)(...))[i]` operands). Every intermediate is worse than the saved best, so the rewrite is one step. prove_chain
`--families all` from the saved best: no child of the first 400 of 2,572 improves on 370.

What is controlled evidence and what is one function: one function. The loop recovery has no library family yet (the
pinned release and decomp-repair main checked); it is on the repair list beside its siblings (nested cursor loops over
record members and byte rows).
