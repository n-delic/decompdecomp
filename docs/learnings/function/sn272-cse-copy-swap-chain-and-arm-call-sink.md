---
title: A HUD switch: a chained copy dodges cse's copy swap, and a consumer call in both arms keeps a call result in v0 (250 -> 0)
kind: function
compiler: SN64 GCC 2.7.2 (sn-n64-272-0001) -G0 -mips3 -mgp32 -mfp32 -O1
evidence: verified
date: 2026-12-07
---

What the function (or case) looked like and the exact compiler and flags:

A 706-instruction HUD function of an N64 racing game (micromachines64turbo, func_800EE494), filed under
gcc-2.8.1-pm-sn-as but built by SN64 GCC 2.7.2 (0001) `-G0 -mips3 -mgp32 -mfp32 -O1` (the compiler map says so; the
closer attempt was kept under that profile at 250). A switch places two sprites at `x` and a copy `x2 = x`; the target
computes `x` in `$a3` and copies it to `$s1` (`subu $a3,$a3,$v0; move $s1,$a3`) in three arms.

The source change, and the measured result before and after (scores, the judge used):

Isolated judge (fast_judge, sn-n64-272-0001 profile):
- 250: `var_a3 = hudGroupFrameA + ((~(w + 0x20)) + 1); var_s1 = var_a3;` gives `subu $s1; move $a3,$s1`. cse.c's
  "(set REG0 REG1)" special case swaps the destinations when the copy's destination lives longer (make_regs_eqv makes
  it the qty's first reg), so the value is computed in `$s1`.
- 320: `var_s1 = var_a3 = E;` goes through a temporary, so no swap, but `x` gained refs (m2c's `+ ((~e) + 1)` sets it
  three times) and its allocation priority passed `y`'s: `$a2`/`$a3` swapped.
- 220: `var_a3 = hudGroupFrameA; { s32 h = temp_v1_3; s32 w = h + 0x20; var_s1 = var_a3 = var_a3 - w; }` (and
  `var_s1 = var_a3 = hudGroupFrameA - 0x20;` in the third arm). Without `h` (665) the sign-extended s16 is built in `w`
  and cse cannot share it with the later `temp_v1_3 / 2`.
- 0: `{ s32 fmt; if (c == 2) fmt = getHudString(0x2C); else fmt = getHudString(0x2D); sprintf(sp40, fmt, n); }` ->
  `{ u8 *buf; if (c == 2) sprintf(buf = sp40, getHudString(0x2C), n); else sprintf(buf = sp40, getHudString(0x2D), n);
  ...; sprintf(..., buf, spA8, ...); }`. `fmt` set in both arms is a pseudo across the join that global.c gives `$a1`
  (local-alloc already put the gameState load in `$v0`); with the consumer in each arm the result stays in `$v0`, and
  the post-reload jump pass cross-jumps the identical tails. `buf` assigned in each arm is the one pointer the target
  keeps in `$s2`.

Failed experiments that would otherwise be repeated:

- Any single call with the id chosen first (`getHudString(c == 2 ? 0x2C : 0x2D)`, if/else or switch assignments of a
  local id, u8/s16 ids, `id--`/`id++`): jump.c's store-flag conversion (case 3: 0x2C's bits are a subset of 0x2D's,
  BRANCH_COST 2 for the default R4000) turns it branch-free (1005).
- The consumer in both arms without the pointer: 500 (`sp40` rebuilt with `addiu $a0,$sp,0x40`); the pointer set
  before the `if`: 60.
- Moving the copy statement later in each arm, unused labels before it, `do {} while (0)` around it: worse or neutral.
- `hudGroupFrameA - (w + 0x20)`: fold distributes the constant (`(A - 32) - w`), 770.

What is controlled evidence and what is one function:

One function, judged byte-identical by the isolated judge; the app's trial scored 1 only because the judge could not
read the switch's jump table (`D_800CE058`, in the raw bytes before the code run; fixed by #5896, live after the app
restarts). The cse swap rule and the store-flag conversion are read from the compiler source
(sn64-gcc-2.7.2-source/cse.c, jump.c). Families: decomp-repair `copy_chain_assign` (with `copy_chain_negated_subtract`)
and `arm_call_result_sink`.
