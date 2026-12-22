---
title: One call after the join from locals both arms reuse, and a read written above an inlined sqrtf (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: controlled
date: 2026-12-22
families: pointer_slot_base_local, sqrtf_nan_check_load_first
---

What the function (or case) looked like and the exact compiler and flags:

A 263-instruction N64 track-point frame builder (KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2`, the project's own
profile). It reads a point and the direction to the next one from a track slot's `Vec3s` array (or a global point list),
normalises the direction, then either snaps to the surface and turns the frame by `asinF` and the transform's yaw, or
fills a 3x3 frame from the direction. Both arms reach one `neg.s $fa0, $fs0; jal func_800C8E00; move $a2, $s0` tail:
the snapped arm with `mov.s $fs0, $fv0` after `sinf` and `mov.s $fa1, $fv0` after `cosineF`, the other arm with
`lwc1 $fs0, 0x20($sp); lwc1 $fa1, 0x28($sp)`. In that other arm the square root lives in `$fa1`
(`sqrt.s $fa1, $fa0`) and the frame's sine in `$fs0`. The saved best (6425, a small model's) assigned `cosineF`'s
result to the wrong variable and indexed with byte offsets.

The source change, and the measured result before and after (scores, the judge used):

The app's judge (`fast_judge`, then `compile_and_diff`), each step from the previous one:

1. Written from the target with records (`TrackSlot { ...; u16 next; ...; u16 count; Vec3s *points; }`), the matched
   callees' prototypes (`f32 asinF(f32)`, `void func_800C8E00(f32, f32, f32 *)`, `u16 *snapToTrackSurface(...)`) and
   the snapped arm's call as `func_800C8E00(-sinf(a + yaw), cosineF(a + yaw), arg2)`: 6435 -> 900.
2. The call written once after the `if`/`else` from two locals each arm sets last (`s = sinf(..); c = cosineF(..);`
   and `s = dir[0]; c = dir[2];`): 845.
3. The other arm's own float locals written as those two: `c = sqrtf(..)` for the length and `s` for the sine
   (`s = dir[1]; if (dir[2] < 0.0f) { s = -s; }`). Each alone: 590 (`c`) and 470 (`s`); together 190. One pseudo each
   gives the arm the call's argument registers.
4. The library's `pointer_slot_base_local`: `base = trackSlots; e = (TrackSlot *) (arg0 * sizeof(TrackSlot) + (s32) base);`
   (and the same for the point list), which puts the scaled index first in the `addu`: 185 -> 120. Without the base
   locals (the casts on the globals directly) 60, so the locals are what does it.
5. `s = dir[1];` written above `c = sqrtf(..);`: 0. KMC GCC expands `sqrtf` as `sqrt.s`, `c.eq.s` and a `bc1t` over
   the library call, and that branch ends the block: a load written after the call stays behind the fallback and the
   `c.eq.s`/`bc1t` gap is a `nop`; written first, the scheduler puts it in that gap (`c.eq.s $fa1, $fa1; lwc1 $fs0,
   0x24($sp); bc1t`). decomp-repair rule `sqrtf_nan_check_load_first` (#4657) makes this child, gated on a load in that
   gap.

Failed experiments that would otherwise be repeated:

- The pinned library from 845 takes `call_into_arms` (620), `store_run_order` (615) and `pointer_slot_base_local`
  (610), and never 190: `disjoint_local_merge` judges lives by text spans and offers only the address-taken `yaw` as
  a partner (repair list 1797974232-1107 asks for per-arm flow, and for the call hoisted out of the arms).
- From 120 no child of 1,442 (every family, no cap) improves; the read's order was the only step left.

What is controlled evidence and what is one function:

Steps 3 and 5 are controlled: one edit each from the same source, judged alone and together. The `sqrtf` scheduling
explanation is an observation from this function's two compiles (the gap is `nop` with the read after, the read with it
before); the shared-tail allocation is one function.
