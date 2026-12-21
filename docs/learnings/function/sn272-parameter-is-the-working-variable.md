---
title: a narrow parameter reset from a halfword frame slot is the working variable, and the slot its entry copy (SN GCC 2.7.2)
kind: function
compiler: SN GCC 2.7.2 (sn-n64-272-0006) -G0 -mips3 -O2 -mgas
evidence: verified
date: 2026-12-21
---

What the function looked like: a 155-instruction N64 text drawer (eight parameters: font, string, x, y, three colour
bytes, an alpha word) that draws each character once, or twice offset by `gFadeAlpha / 30` when a scene flag is set,
and goes back to the starting x on a newline. In the target the x parameter is copied straight into its saved register
in the prologue (`move $s2, $a2`) and also stored as a halfword (`sh $a2, 0x20($sp)`); the newline reloads it with
`lhu $s2, 0x20($sp)`.

The source change and measurements (app judge, `sn-n64-272-0006 -G0 -mips3 -O2 -mgas -meb -mhard-float`):
- `u16 x0` parameter, `s32 x = x0;` working local, `x = x0;` on a newline: 1317 (the copy is loaded with `lhu`
  before the loop and every saved register shifts).
- `s16 x` parameter used as the working variable, `s16 startX = x;` at entry, `x = startX;` on a newline: 30
  (only the prologue's `$s2`/`$s3` save order left). This is how the matched neighbour that draws text another way is
  written.
- `y` widened from `s16` to `s32` in the parameter list (decomp-repair `narrow_widening` makes this child): exact.
Under `sn-n64-272-0004` the same exact source scores 2225: the function's profile was changed to 0006 by a compiler
trial.

Failed experiments that would otherwise be repeated: one call with the arms choosing the x argument (`xx = ...`,
4502); `text++` inside the call's argument instead of after the `if`/`else` (2112); `startX` assigned after the alpha
code instead of at its declaration (2097); `u16 startX` (30, no change).

What is controlled evidence and what is one function: one function, exact. The rewrite is queued for the permuter as
repair request 1797887959-1d5e.
