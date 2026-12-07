---
title: hud display list builder switch tail
kind: function
compiler: SN GCC 2.7.2 (sn-n64-272-0001-as0004) -G0 -mips3 -O1
evidence: verified
date: 2026-12-07
---

What the function (or case) looked like and the exact compiler and flags:

A 586-instruction N64 overlay HUD draw routine: three float angles and three s16 positions build a matrix, then a
`switch` on the slot kind emits display-list commands through a global cursor (`p = cursor; cursor = p + 8;
p[0] = w0; p[1] = w1;`). Four cases load two textures; m2c reached the second load through `goto block_22` into the
last case. The function's profile was SN GCC 2.7.2 `-O1`; the closer profile was `sn-n64-272-0001-as0004 -G0 -mips3
-O1 -mgas -meb -mhard-float` (now applied per function). Tells: callee-saved floats saved with `sdc1` of even
registers only, and the command constants (`0xE8000000`, `0xE6000000`, ...) held in `$t0`-`$t3`/`$a1`-`$a3` across
the copied tail.

The source change, and the measured result before and after (scores, the judge used):

Saved best 7280 (own profile) / 4880 (as0004). Under as0004:
1. Copy the `goto` tail into each of the four cases (`switch_label_arms`): 4880 -> 3515. The constants are then CSE'd
   per case and jump2 cross-jumps the identical tails back together, which is why the target keeps `0xE8000000` in
   `$t2` across the join.
2. Float parameters declared `f32` and used directly (no `u32` + union copies): -> 3335.
3. The copied tail's cursor temporaries declared per copy (block scope): the shared names were one global pseudo
   each and took `$v1` where the target's old cursor is `$v0`. Down to 3 differing rows. decomp-repair #2816 makes
   `switch_label_arms` do this for pointer temporaries (it only scoped integer ones).
4. The `arg6 < 8` block: table rows as typed structs (`HudSlot[arg6]` of 0xB80 bytes, a 48-byte row, a 2-byte key),
   the 1-byte flag table as `extern u8 D_802286B8[]` (gives `lui $at; addu $at,$at,$s3`, the target's operand order;
   the raw-address macro gave `addu $at,$s3,$at`), and base-first addressing through separate base pointers:
   `rbase = (Row *)&table; rs = rbase + arg6; kbase = (s16 *)&keys; key = kbase + arg6;` -> 0. The base must be its own
   variable: `rs = base; rs += arg6;` ties the sum to the base's register, `rs = (Row *)&table + arg6` emits the shift
   before the `lui`.

Failed experiments that would otherwise be repeated:

- Raw-address macros for overlay data used by address (`&D_8022xxxx`): gcc builds the constant with `lui; ori`, the
  target has `lui; addiu` (symbol relocations). The diff's `i` rows on symbolic `%hi/%lo` versus the target's raw
  immediates cost score but not the exact-byte verdict: keep the symbols.
- `-mfp64`, `-mgp64`, other SN builds (0004/0006, 2.8.1) and KMC: all far worse.

What is controlled evidence and what is one function:

One function, matched in the app (score 0). Step 3 measured on the library child (44 -> 24 differing rows).
