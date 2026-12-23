---
title: IDO 5.3 u8 parameter: an empty second test leaves uopt's CSE slot, the masked value spilled in the branch delay slot
kind: finding
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-23
---


What the function (or case) looked like and the exact compiler and flags:

- A 27-instruction N64 function `(void *obj, u8 state)` that calls three functions when `state == 1`, in a project defaulting to
  `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`, stuck at 15 (every row right but
  the mask's temp, `$t7` for `$t6`, and `sw $zero` for the target's `sw $t6, 0x1c($sp)`).
- Target: frame 0x20, `andi $t6,$a1,0xff; addiu $at,$zero,1; sw $ra; sw $a0,0x20; sw $a1,0x24; bne $t6,$at; sw $t6,0x1c($sp)`,
  the object reloaded from 0x20($sp) before each call. The word at 0x1c is read by nothing.

The source change, and the measured result before and after (scores, the judge used):

- Profile `ido-5.3` with the same flags (app `compiler_experiments` trial, applied with `suggest`), plain `u8` parameter, and the
  one source change: `if (state == 1) { ...calls... } if (state == 2) { }`. 15 -> 0 (fast_judge and the app).
- Why: uopt gives a promoted `u8` compared twice a 4-byte CSE slot; the second test's branch is deleted with its empty body,
  the slot and its spill stay, and the spill fills the first branch's delay slot.

Failed experiments that would otherwise be repeated:

- Plain `if (state == 1)` alone: 157 (frame 0x18, no slot). `else if (state == 2) { }`: 157. `&&` and `||` pairs, nested tests: 338-644.
- Home-pointer scaffolding (`&arg0`, `&arg1`, `s32 sp18[2]`, `sp18[1] = state`) under 5.3: 20 for 100+ spellings (a store before
  or in the branch, array/pointer/struct locals, casts, layouts); each leaves one temp too few (`$t8` for `$t9` from the first
  reload on), because the scaffold has no dead second test to consume it. Under 7.1 the same source gives 255.
- Every 7.1 spelling: 15 at best (the mask lands in `$t7` or `$v0`).

What is controlled evidence and what is one function:

- One function. The takeaway: a target with one unread word at the frame's top holding a masked `u8` and its spill in a delay
  slot is a plain `u8` parameter with a trailing empty test of a constant the function never tests; try 5.3 first (see
  ido-53-u8-param-delay-slot-mask.md). Queued for the permuter as repair request 1797985682-da94.
