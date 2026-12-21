---
title: a text loop's reloaded character stepped in place keeps a saved register; a fresh glyph local frees it (SN GCC 2.7.2)
kind: function
compiler: sn-n64-272-0006 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-21
---


What the function (or case) looked like and the exact compiler and flags:

- `forsaken/func_800C8BE0` (177 instructions, N64), SN GCC 2.7.2 build 0006 `-G0 -mips3 -O2 -mgas -meb -mhard-float`
  (saved under build 0004, best 2383 there; 2175 under 0006). A text drawer: a prim colour command whose alpha is
  faded (`a <= gFadeAlpha ? 0 : a - gFadeAlpha`, scaled by `0.6666667f` under a scene flag), then a loop over the
  string's bytes: a space adds the font's first width, a newline restores a saved start x (`sh $a2,0x18($sp)`, then
  `lhu $s3,0x18($sp)`: every saved register is taken) and adds the font height, any other byte draws a glyph once or
  twice (x minus and plus `gFadeAlpha / 30`) and adds `width[glyph] + 2`.

The source change, and the measured result before and after (scores, the judge used):

- A plain rewrite from the target (no saved best's scaffolding) judged **660** under 0006 (2580 under 0004).
- The loop byte `c` stepped in place in the glyph arm (`c -= 0x20;`) put the byte load in `$s2`; a fresh local
  (`u8 glyph; ... glyph = c - 0x20;`, every later read in the arm renamed) leaves `c` in `$a0` as the target does.
  Together with the fade guard written with the parameter on the left (`if (a <= gFadeAlpha) a = 0; else a -= gFadeAlpha;`)
  and the font as a record (`struct { u8 height; u8 width[1]; }`, `font->width[glyph]` gives `addu $v0,$s7,$v0`):
  660 -> 35 -> 30 -> **0** (`fast_judge.py`, then the app's `compiler_experiments` trial, exact, applied with `suggest`).
- The scaled alpha is `(u32) (a * 0.6666667f) & 0xFF`: GCC's unsigned conversion makes the `c.le.s` / `sub.s` /
  `or 0x80000000` pair itself, and reorg copies the `andi` into the jump's slot. The saved best's hand-written
  expansion of it was not needed.

Failed experiments that would otherwise be repeated:

- The guard as `gFadeAlpha >= a` (35/30, register rows only), as `a = gFadeAlpha >= a ? 0 : a - gFadeAlpha` (910),
  with `s32 a` and `(a & 0xFF)` reads (760), or through a copy `a_` of the parameter (65).
- The library's chain from the 660 rewrite (`prove_chain.py --families all`) reaches 35 (else_if_arm_swap,
  address_association) and no child of 782 improves: the fresh-local split is the missing step (repair request
  1797886344-3e70). From the 30 state with the split made, compare_sides_locals finds the guard's order by itself.

What is controlled evidence and what is one function:

- One function, verified by the app's judge (matched 0 under its per-function 0006 profile).
