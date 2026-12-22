---
title: Two float flags ORed into a later call argument: the fraction operand set before the first flag, the OR staged as a u8 (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

An N64 racing game's fade update, 135 instructions, `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2` (the function's own
profile, unchanged). It computes `t = (end - gGameTime) - 1.0f`, `q = t * 4.0f`, two 0/1 flags (`t < 0.0f` and the
fraction `q - (s32) q < 0.5f`), returns early in one game state, else passes `a | b` to a setter and scales a
0xC0/0xFF alpha by `t` into a byte field (a float to unsigned conversion, GCC's `fixuns_truncsfsi` ladder).

The target's first block reads `c.lt.s $fs0, $fv0; trunc.w.s; mfc1; mtc1; cvt.s.w; bc1t L; sub.s` (the fraction's
conversion and subtraction before the first flag's branch, the subtraction in its slot) and `beqz $v0, L; or $a1,
$a0, $v1` (the OR in the state test's slot, the second flag in `$v1`).

The source change, and the measured result before and after (scores, the judge used):

From the saved best (an m2c draft plus search scaffolding, 2140), judged with the app's judge-worker
(`fast_judge.py`), the final source confirmed with `compile_and_diff`:
1. m2c's conversion ladder (shared by both value arms through `goto block_13` / `goto block_14`) written as the plain
   conversion in each arm, `dst = (u8) (u32) v;` (or `dst = v;` with `dst` a `u8` member): 2140 -> 1060.
2. The search's `(void)&temp;` frame pin dropped: 1060 -> 1080 (the frame is the target's 0x28 now; alone from the
   saved best it is 2160).
3. The second flag's operand computed into its own `f32` local before the first flag (`frac = q - (s32) q; a = t <
   0.0f; b = frac < 0.5f;`): 1080 -> 370. Reusing `q` for the fraction instead leaves 10 (the `4.0f` constant takes
   another register).
4. `c = a | b;` right after the flags, before the early-return `if`, and the call given `c`: 370 -> 15.
5. `c` declared `u8`: 15 -> 0. Every spelling of the OR (`a | b`, `b | a`, `c = a; c |= b`, the comparisons written in
   the OR, flag types `u8`/`u32`) stayed at 15 with an `s32` `c`: the second flag took `$a1` through its copy
   preference into the `s32` OR (explain_regs.py). Declaration order made no difference.

Steps 3 and 4 each pay alone from step 2's state (370; 575 for 4 with the `u8`) and reach 0 together in either
order: decomp-repair rules `float_flag_operand_before_first_flag` and `float_flag_pair_or_argument_byte_local`
(#4312). Step 1 is `unsigned_conversion_repairs`' `joined_arms`, which misses this form (a value set before the inner
`if`, a member destination, `(u8)` casts) and whose general path writes an unfaithful child for it (the field store
dropped): repair request 1797935610-468f. Step 2 is `void_address_fence_strip`.

Failed experiments that would otherwise be repeated:

- The whole function written plainly with the flags as `a = t < 0.0f; b = (q - (s32) q) < 0.5f;` and `f(p, a | b)`:
  1080 (the first block's order: the fraction after the first branch, the OR after the state test).
- A single store after the arms' if/else (`v = ..; } else { v = ..; } dst = (u8) (u32) v;`): 3000. Keep the store in
  each arm.

What is controlled evidence and what is one function:

One function; each step's score is the app's judge on the same source with one edit. The register reason for step 5
(the copy preference into the `s32` OR) is explain_regs.py's reading of the greg dump; why the `u8` local changes it
was not traced in global.c (hypothesis: the narrowing makes the OR's pseudo another mode, so its copy into `$a1` no
longer pulls the second flag there).
