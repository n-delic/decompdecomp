---
title: IDO -O1, a store in a branch's slot where the target has a nop is the unread copy of a compared global; the rest is unused frame
kind: function
compiler: ido-7.1 -g3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

Two N64 object updaters of 54 and 117 instructions, IDO 7.1 `-g3 -O1 -mips1`, on a profile without `-g3`. The saved C tested a pause flag
as `(__cmp_global_0 = G) == 0`, a copy a search made. At `-O1` that local has a frame home: `sh $t6, 0x1c($sp)` in the slot of the
`bnez` where the target has a `nop`.

The source change, and the measured result before and after (scores, the judge used):

App's record 324 and 338, exact in the app after. Standalone judge, right profile, saved C first:
- 117 instructions: 218 -> 18 with `G == 0` -> 0 with `s32 pad[10];` above `s16 sp1E;`. The decomp-repair rule
  `global_compare_local_fold` and then `ido_sp_frame_gaps` make both steps.
- 54 instructions: 204 -> 4 with `G == 0` -> 0 with `s32 pad[10]; s16 sp7E; s32 pad2[25];`. The frame is 0xA8 and the only local
  is at 0x7E, so there is a hole above it and one below it. 24 words below are exact too, 26 give 15.

Failed experiments that would otherwise be repeated:

- One pad of the whole size above or below the local gives the right frame and the wrong home (4 with it below).
- `ido_sp_frame_gaps` pads above the lowest local only: 15 on the second function (requested on the repair list).

What is controlled evidence and what is one function:

Two functions of one game. The copy pays at `-O2` in other functions (`ido_global_compare_local_assign`), so drop it when the level
turns out to be `-O1`.
