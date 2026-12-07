---
title: scene slot builder guarded or arms and phantom stack array
kind: function
compiler: sn-n64-272-0001-as0004 -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-07
---

What the function (or case) looked like and the exact compiler and flags:

A 429-instruction N64 racing-game scene-slot builder (a loop over collision nodes filling three slot buffers and a
scene-slot table, with an if/else-if ladder on a HUD page selecting per-slot offsets). The function's own profile
(sn-n64-272-0001 -O1) had a best of 941 after 128 attempts; the brief's kept "closer attempt" under
sn-n64-272-0001-as0004 -G0 -mips3 -O1 -mgas -meb -mhard-float scored 641. Exact under that profile, applied with
`suggest` for this function only.

The source change, and the measured result before and after (scores, the judge used):

Isolated judge (`fast_judge.py --toolchain sn-n64-272-0001-as0004 --replace-flags=...`), confirmed by `suggest`:

1. 641 -> 491: the slot read went through a second, phantom `u8 sp[12]` array at `+ 0x10`; reading at `- 0x10`
   made the address land at the real array (only the frame stayed wrong). Intermediate step only.
2. 491 -> 16: `else if (g && (p->x == g || (g && p->x == 0x19))) S else T` written as two arms
   `else if (g && p->x == g) S else if (g && p->x == 0x19) S else T`. As one test the inner `g` is proved and
   dropped and the field load shared; the target re-tests `g` (`li v0,0x16; bne v1,v0`) and reloads the field.
   Family: decomp-repair `guarded_or_else_arm_split` (`or_arm_split` refuses the guarded form when an `else`
   follows; it does split the flat `(g && a) || (g && b)` form, which also scored 16).
3. 16 -> 0: drop the phantom array and read the real one by the byte offset the code already computed,
   `*(s32 *)((u8 *) sp10 + off)`: the frame drops 0x58 -> 0x48. Removing the array but reading `sp10[i]` scored 120
   (loop.c hoists `&sp10` into a saved register for both uses). Family: `phantom_stack_array_retarget`.

Failed experiments that would otherwise be repeated:

- Shrinking the phantom array (`u8 sp[1|4|8]`) leaves the frame at 0x58: 16.
- Comparing against the literal `0x16` instead of the page variable makes no difference (641 / 16).
- Every existing family (`decomprepair propose`, 309 and 315 children) on the before-sources of steps 2 and 3: none
  below the parent.

What is controlled evidence and what is one function:

One function; the compiler-pass explanation for step 2 is a hypothesis (not traced in the compiler source).
