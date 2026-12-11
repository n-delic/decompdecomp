---
title: IDO beq operand order on local-vs-global compare: move inline assign into branch with a reused disjoint local
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-11
---

What the function (or case) looked like and the exact compiler and flags:

A 69-instruction N64 display-list dispatcher (`func_8021EC9C`, IDO 7.1, flags above) whose saved best scored 5 with a
single residual difference: `beq $t7, $v0` in the target versus `beq $v0, $t7` in the candidate. The saved C wrote
`if ((cur = D_8024E874) != (*(&D_8024E794))) { ... cur ... }` followed by a counted loop using `s32 var_s0` wrapped in
a `/*__repair_loop_weight*/do { ++var_s0; } while (0);` fence.

The source change, and the measured result before and after (scores, the judge used):

1. Rewrite `if ((cur = D_8024E874) != (*(&D_8024E794)))` to a direct global comparison `if (D_8024E794 != D_8024E874)`
   with the load assignment moved inside the branch (`var_s0 = D_8024E874;`), reusing the disjoint loop counter `var_s0`
   and removing `s32 cur;`.
2. Unwrap the `/*__repair_loop_weight*/do { ++var_s0; } while (0);` fence (or write the loop as a plain `for` loop).

Measured with the standalone judge and confirmed in the running app:
- Saved best: 5 (`beq $v0, $t7` vs target `beq $t7, $v0`).
- Moving `cur = D_8024E874;` inside `if (D_8024E794 != D_8024E874)` alone: 5 -> 280 (`beq` operand order fixed to
  `beq $t7, $v1`, but `cur` displaces `$v0` and shifts CSE temporaries `$v0`/`$v1` to `$v1`/`$a0`, displacing the `beq`
  delay-slot `lui $a0`).
- Reusing `var_s0` inside the branch (dropping `cur`) alone: 5 -> 35 (`$v0`/`$v1` and `beq $t7, $v0` match, leaving
  only a 7-row `$s0`/`$s1` swap in the loop caused by the loop-weight fence on `var_s0`).
- Combined change (reusing `var_s0` inside `if (D_8024E794 != D_8024E874)` and unwrapping the loop-weight fence):
  **5 -> 0** (byte-identical, 69 instructions, app judge).

decomp-repair `cond_assign_global_compare_reuse` emits the combined child directly (`child 0: score=0` from the saved
best).

Failed experiments that would otherwise be repeated:

- Swapping comparison sides (`(*(&D_8024E794)) != (cur = D_8024E874)`), `u32`/`register` on `cur`, swapping `extern`
  or local declaration order, `(&D_8024E794)[0]`, `(struct { s32 v; } *)&D_8024E794`, `== {} else {}`, `goto`, and `+ 0`
  all stayed at 5 (hypothesis: IDO 7.1 canonicalizes `beq` with the colored local `$v0` ahead of a direct global load
  `$t7` regardless of C operand order).
- Separate `cur = D_8024E874; if (D_8024E794 != cur)` scored 65 (hoisted `lhu` above `lw`, `beq $v0, $t7` unchanged).
- Loading `prev = D_8024E794` into a local scored 645.
- Dropping `__base_D_8024E794` and comparing globals directly (`if (D_8024E794 != D_8024E874)`) fixed `beq $t7, $v0`
  but scored 1290 because IDO CSE'd `&D_8024E794` into `$a0`.

What is controlled evidence and what is one function:

One 69-instruction function matched in the app; the combined `cond_assign_global_compare_reuse` family reproduces
5 -> 0 from the saved best under the standalone judge. The IDO local-vs-global `beq` canonicalization explanation is
marked as a hypothesis (IDO source is unavailable).
