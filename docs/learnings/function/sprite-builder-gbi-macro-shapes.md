---
title: A sprite display-list builder 470 -> 0: gbi macro shapes for the tile masks, the clamp and the tile size
kind: function
compiler: sn-n64-272-0001 -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-07
---

What the function looked like: a 552-instruction N64 HUD sprite builder (SN GCC 2.7.2 `-O1`, the function's own
profile; no profile change) that writes about 25 display-list commands through a global cursor: render modes, a 4-bit
texture load (`gDPSetTextureImage`, `gDPSetTile` with masks from the width and height, `gDPLoadBlock`, `gDPSetTileSize`),
then `gSPScisTextureRectangle` with the coordinates clamped at zero. The width and height parameters stay raw in
`$s5`/`$s7` and are sign-extended at every use; the saved best (470) was a search's draft with an `s16` copy of each.

The source change, step by step (every score from the app's judge, `fast_judge` and `compile_and_diff`):

1. 470 -> 290: the rectangle's clamp `(endX * 4) & ((s32) ~(s16) (endX * 4) >> 31) & 0xFFF` with `u32 endX = x + w`
   written as the macro's `MAX((s16) (x), 0)`: `((s16) ((x + w) << 2) > 0 ? (s16) ((x + w) << 2) : 0) & 0xFFF`. The
   target adds the unextended parameters (`addu $v0, $fp, $s5`); only this shape lets combine drop the `sra` of `w`.
   The ternary alone stayed 470; with `* 4` instead of `<< 2` it was 570; with the sum kept in its `u32` local, 570.
   Family `narrow_sign_max_ternary`.
2. 290 -> 150: the two mask ladders (a `?:` chain of whole words for the height, `0x07004000`...`0x0702C000`, then a
   ladder of nested `if (w >= 3) { v = hi | 0x20; ...` for the width) written as one expression,
   `0x07000000 | (LOG2(h) << 14) | (LOG2(w) << 4)` with `LOG2(x)` a `?:` chain over 3, 5, 9, ... 0x401. `fold`
   distributes the `|` over the constant arms, so each width arm is an `ori $v0` in a branch slot, as in the target. The
   width ladder alone as a chain made it worse (1815): the two must be one expression. Family `threshold_ladder_log2`.
3. 150 -> 70: four dead `dlp = &gfxCursor;` statements (a local never read) removed. Dead, yet they moved the cursor's
   address to another register. Family `write_only_local_drop`.
4. 70 -> 50: `(s32)((u32)w << 16) >> 14` written as `(s16) w << 2`. Family `narrow_scale_shift_pair`.
5. 50 -> 0: `{ u32 a = ...; u32 b = ...; p[1] = a | b; }` written as the one expression (the `gDPSetTileSize` word).
   Family `block_initializer_run_inline`.

None of the library's families (the pinned release or decomp-repair main at the time) produced any of the five
steps from the source before it (`decomprepair propose`, every child judged).

Failed experiments that would otherwise be repeated: making the width and height parameters `s32` and using them raw
in the sums (914 to 1672: a second pseudo for the parameter); `(u16)` casts in the sums (500-570).

What is controlled evidence and what is one function: one function; each step was judged alone and in sequence. The
remaining `scaffolding` in the matched source is the search's own (`arg0 = arg0_in` copies, the `NEXT` macro): not
needed by the five steps, left as matched.
