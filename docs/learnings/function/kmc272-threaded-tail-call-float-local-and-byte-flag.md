---
title: A jump-threaded guarded call written once after its if tree, an int read once as (f32) declared f32, and an unused reload slot from an s8 min (KMC GCC 2.7.2)
kind: function
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

## Symptom

A 251-instruction N64 racing game's checkpoint handler (a racer crosses a track segment: lap count, a minimum of laps
left, a time bonus scaled by difficulty, then lap-time records). The saved best stood at 899 with every block in place
but: a frame of 0x30 where the target has 0x28 (no instruction uses the extra 8 bytes), `move $v0, $a0` where the
target tests a stored flag with `andi $v0, $a0, 0xFF`, a `j` back to a second `jal recordLapTime` where the target has
one call, and the float bonus converting its integer operand (`mtc1; nop; cvt.s.w`) late, next to the multiply, where
the target converts it right after the `lh` that loads it.

## Source change and measured result

Five edits, each judged with the app's judge (fast_judge), from the saved 899:

| edit | alone | the other four applied, without it |
|---|---|---|
| E1: `if (G == 0) recordLapTime(s1);` copied at three arm ends (`else if (G == 0) { call; }` twice and the deepest arm's last statement) written once after the `if` tree; the deepest arm's body becomes `if (G == 0 && H != 0) { ... }` | 789 | 125 |
| E2: the stored-then-tested flag `s8 f; f = 0; if (c) { f = a == b - 1; } D = f; if (f && ...)` declared `u8` | 699 | 215 |
| E3: `s32 v3;` set from a halfword in each arm and read once as `(f32) v3`, declared `f32` with the cast dropped | 569 | 345 |
| E4: the `min` local `s8 v1 = G; if (a1 < v1) v1 = a1; G = v1; if (v1 == 1)` as `s32 m` with `if ((s8) m == 1)` | 910 | 154 |
| E5: `s32 s3;` read only as `((u8) s3)`, declared `u8` | 944 | 120 |
| all five | | 15 |
| then `G += v3 * (...)` for `G = ((...) * v3) + G` (the `+=` alone 5, the operand swap alone 10) | | **0** |

- E1 is jump threading: the float path's own test of `D_8014AC7A` branches straight past the single
  `lbu D_8014AC7A; bnez; jal` that follows the tree, so the source tested it once after the tree. Three copies give two
  calls and a `j` to the join.
- E3: with an `f32` local each arm converts and cross-jumping merges the two `mtc1; cvt.s.w` tails, so the conversion
  sits right after the join, before the rest of the expression. No spelling of the expression with `(f32) v3` moves it.
- E4: the extra 8 bytes of frame are a pseudo combine left in a `use` (the sign extension of the `s8` min for its
  compare, `(use (reg 138))` in `.lreg`) that got no hard register: reload gave it a stack slot and the frame keeps it
  though no instruction reads it. `passes.py --save` and a grep of `.greg` for `(mem:SI (plus:SI (reg:SI 29 sp)`
  found it in a minute. A word local with the narrowing at the compare has no such pseudo.

## Failed experiments

- Removing the float statements, the `getTimeSinceMark()` argument or the `gGameTime` stores one at a time: the frame
  stays 0x30 (the slot is not theirs).
- The min written on the global (`if (a1 < G) G = a1; else G = G;`): 1635; as a conditional expression: 785 (frame
  right, the `move` row stays); reusing the float block's `v3` for the min: 860 (ties the two values' registers).

## Library

E4, E5 and the last order step are in the library already (`narrow_widening`, `local_width`, `allocation_lever` twice).
E2 and E3 are rules `stored_comparison_flag_unsigned_byte` and `converted_int_local_float` (decomp-repair #4226).
E1 is on the repair list (1797922489-f08a): it needs a block walk (three nesting depths, nested braces in the deepest
arm), which a rule's regex cannot balance.

## Controlled evidence and one function

One function; each edit's score alone and with the others is controlled (the same judge, the same profile). The E3 and
E2 rules reproduce the hand scores from the saved best (569, 699) and from the leave-one-out states (15 each).
