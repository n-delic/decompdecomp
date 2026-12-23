---
title: A clipped texture-rectangle drawer from SDK macros per arm, and a two-bit mask test as && (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

A 363-instruction frameless leaf of an N64 racing game, gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 (the function's own
profile). Six arguments (x0, y0, x1, y1, s, t). It clips the rectangle to the viewport globals, moving s or t by the
clipped amount depending on two flip bits (4: S, 8: T) of a mode-flag global, adds a screen offset read as two `s16`s,
then draws one texture rectangle: in copy mode (a render-mode global is 0) with dsdx/dtdy of ±0x1000/±0x400 and the
corners `x << 2`; otherwise with a step of 0x200 or 0x400 (a 0x8000 flag doubles the coordinates first) and the far
corners `(x + 1) << 2`. Flag 2 picks the flipped rectangle (0xE5). The saved best was m2c's draft at 16025: crossjumping
had merged the five arms' packet tails, so the draft carried the opcode word, a coordinate field and the F1 word in
locals set before `goto block_N`, and merged constants (`0x10000400`, `0xF0000000 | 0x400`).

The source change, and the measured result before and after (scores, the judge used):

1. Written from the target, each arm as one SDK macro on the global cursor and nothing shared by hand:
   `gSPTextureRectangleFlip(gfxDLPtr++, x0 << 2, y0 << 2, x1 << 2, y1 << 2, 0, s << 5, t << 5, 0x1000, 0x400);`,
   `s += x1 - x0; gSPTextureRectangle(gfxDLPtr++, ..., 0xF000, 0x400);` and so on, the clipping copied from the matched
   fill-rectangle sibling beside it (`if (((x1 < x0) | (y1 < y0)) == 0)`). 16025 -> 820 at the first compile. The
   macro's three uses of `gfxDLPtr++` are right: the member stores do not alias the scalar global in 2.7.2, so the
   cursor is loaded once and stored back after each packet, as the target does. The `& 0xFFFF` on a step that is only
   ever 0x200 or 0x400 leaves no `andi` (combine's nonzero bits), so the macro's masks need no help.
2. The only rows left: the target loads the flag global again for the `& 0xC` test (`lw $v0; addiu $v1, $zero, 0xc;
   andi $v0, $v0, 0xc; bne`) while the `& 2`, `& 4` and `& 8` tests around it reuse one load. `(gfxModeFlags & 0xC) ==
   0xC` reuses it; `(gfxModeFlags & 4) && (gfxModeFlags & 8)` gives the reload. 820 -> 410 for each of the two sites
   alone, 0 for both (app judge; the app recorded the match). Hypothesis for the mechanism, not traced in cse.c:
   fold_truthop merges the two bit tests into one compare through a reference made with make_bit_field_ref, which cse
   does not take for the earlier load of the global.

decomp-repair rule `mask_pair_equal_conjunction` (#4838) makes step 2 (both sites as one child, exact from the step-1
source). Step 1 is on the repair list as a second case of the cross-jumped display-list tails request: the
`cross_jump_tail_copy` and `gbi_macro_commands` families gave 8 children on the draft and none improved it.

Failed experiments that would otherwise be repeated:

None needed; the m2c draft's own tuning (the saved best) never left 16025.

What is controlled evidence and what is one function:

One function, two sites of the same test; the `&&` spelling was exact at both at once and each alone halved the score,
so the reload is tied to the spelling, not to the code around it. Look for a matched sibling with the same clipping
first: copying its shape gave the clip at once.
