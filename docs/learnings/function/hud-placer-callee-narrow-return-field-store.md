---
title: hud placer callee narrow return field store
kind: function
compiler: SN64 2.7.2 (sn-n64-272-0001) -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-07
---

What the function (or case) looked like and the exact compiler and flags:

A 204-instruction HUD placer in an N64 racing game, SN64 2.7.2 `-G0 -mips3 -O1`. It reads a mode byte, picks a
kind (3/5/7 from the menu history, or a saved byte), then a `switch` (cases 2/3/7, 5, default) places six HUD
elements. Every address is `base+offset` from one `lui/addiu` pair, so all the globals are one struct (`HudState`
at the lowest element), not separate externs. The saved best (2505) was m2c scaffolding with `if (1)`, raw casts and
a hand-built goto switch.

The source change, and the measured result before and after (scores, the judge used):

- Plain rewrite from the target (one struct, a real `switch`, the `sub == 3 / < 3 / >= 8 / < 6` range test as a
  goto ladder, the result in `else` instead of an early return): 2505 -> 230 (fast_judge).
- The call result in a `u16` local (not `s32`): 230 -> 255 but the result register became `$s3` like the target.
- `getHudSlotValue` declared `s16` (or `u16`) instead of `s32`: 255 -> 0, recorded by the app. With a word return
  GCC converts `$v0` through a HI temporary, which local-alloc puts in `$s0`, leaving `move $s0,$v0; move $s2,$s0`.
  `signatures.py` had flagged the return type at claim.
- decomp-repair's `callee_narrow_return` didn't fire because one call's result went into a `u16` struct field, not a
  local; it now accepts stores into a member whose declarations are all one narrow type.

Failed experiments that would otherwise be repeated:

- An `s16 pos = value;` copy in case 5 under an `s32` value: no change (230). Separate locals per case: 235.
- With an `s32` local and the narrow return: 1480.

What is controlled evidence and what is one function:

One function; the callee-return step is reproduced by the family's child (judge 0).
