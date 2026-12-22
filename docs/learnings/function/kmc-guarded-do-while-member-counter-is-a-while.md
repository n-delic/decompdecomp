---
title: m2c's guarded do-while over a member counter is a top-tested while or for (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function looked like: a 44-instruction N64 gear selector. It sets a halfword record member to 1, then walks
the member up to a bound read through the record's first pointer (`*(s16 *)(p->m0 + 0xD4)`). It returns early with a
float store when a product of three table floats, scaled by a member, falls below the float parameter. The saved
best (335, after 22 attempts) was m2c's guarded loop with a local copy of the counter:
`one = 1; p->m442 = one; if (one < B) { do { i = p->m442; ...; i = i + 1; p->m442 = i; } while (i < B); }`.
The rows left were the loop tail: the target reloads `p->m0` into `$a1`, the register the body reads it from, before the
step's `sh`, and it steps a copy of the loaded counter (`move $v0, $v1` in the exit branch's delay slot, then `addiu $v0,
$v0, 1`). Ours stepped `$v1` in place and reloaded the base into `$v0`.

The source change, and the measured result (fast_judge, then the app's compile_and_diff: matched):
- `for (p->m442 = 1; p->m442 < B; p->m442++) { ... p->m442 ... }`: 335 -> 0. This is the submitted source.
- The same loop as `while (p->m442 < B) { BODY }`, with m2c's body and its `i` copy and store-back unchanged: also 0. That
  is the one-edit form the rule writes.

Hypothesis (from the output's shape, not checked in the pass source): GCC 2.7.2 copies a `while`/`for` exit test above
the loop itself (jump.c `duplicate_loop_exit_test`), so the test at the bottom is the loop's own and reads the member
again. A hand-written guard plus `do { } while` is a different RTL shape, whatever the spelling.

Failed experiments that would otherwise be repeated (all 335):
- The guarded do-while with every `i` replaced by member reads and `p->m442++`.
- The guarded do-while testing `p->m442` instead of `i`.
- The step written `p->m442 = i + 1;` or `p->m442++`.
- A separate `next` local (an earlier agent).
- `for (i = p->m442 = 1; i < B; p->m442 = ++i)` is worse (780).
- The pinned library (v0.6.716, `prove_chain --families all`) and a current `decomprepair` with main's rules both stop at
  205 (`loop_weight_scope`). The -O3 `-funsigned-char` profile the notes suggested was not needed.

What is controlled evidence and what is one function: one function. The rewrite is now the decomp-repair rule
`guarded_member_counter_while` (RetroReversing/decomp-repair#4139). Its child from the saved best, from a do testing the
member, and from a guard and test both reading the member each judged 0. It makes no child on sources that are already
`while` or `for` loops, or on a body with `continue` while the do tests the local copy.
