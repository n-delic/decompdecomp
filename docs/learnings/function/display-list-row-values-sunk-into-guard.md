---
title: display list row values sunk into guard
kind: function
compiler: SN64 GCC 2.7.2 (sn-n64-272-0001), -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-12
families: loop_guard_value_sink
---

What the function (or case) looked like and the exact compiler and flags:

A 481-instruction image blitter on an N64 game built with SN64 GCC 2.7.2 (`-G0 -mips3 -O2`). An outer loop walks the
image's height bits and an inner loop its width bits. Each visible tile does several things inside one `if`:
- loads a texture block;
- writes four vertices through a global vertex cursor;
- patches their screen positions with four `gSPModifyVertex` commands;
- emits `gSP2Triangles`.

The two screen rows (`sy0 = 0x1E0 - (y >> 10)`, `sy1 = 0x1E0 - ((y - dh) >> 10)`) are read only by the
`gSPModifyVertex` words.

The source change, and the measured result before and after (scores, the judge used):

All scores are from the session's isolated judge (fast_judge), with the app recording the same numbers.

| From → to | Change |
|---|---|
| 8442 → 8419 | Clean typed rewrite; the image pointer is a local declared after `pix`, which fixes the order of stack slots. |
| 8419 → 6730 | `y = -y; y += 0x78; y <<= 12;` in place of one expression. More references raise y's allocation priority, so it gets the target's `$s4`. |
| 6730 → 6297 | The vertex count `n = ((img->hinfo >> 12) + 1) * 4` goes into a local before the outer loop. A `*(s16 *)` store through the vertex cursor makes the `hinfo` load not invariant, so only a local lets the target hoist the `gSPVertex` word. |
| 6297 → 5417 | `x -= 0xA0; x <<= 12` in place, and the tile size as `th = 0x20; if (hbit * 2 <= 0x20) th = hbit * 2;`. |
| 5417 → 5087 | Statement slide: `x <<= 12` after `y += 0x78`. |
| 5087 → 2326 | `sy0`/`sy1` computed inside the tile's `if`, right after `gDPLoadTextureBlock`, not before the width loop. |
| 2326 → 1260 | Statement order of vertices 2 and 3 against the second and third `gSPModifyVertex`, from a hill climb over statement order. |
| 1260 → 1200 | prove_chain `--families all --max-judged 0`: `store_run_move`, then `byte_store_pointer_sink`. The pointer temporary that `byte_store_pointer_sink` added was dropped later at the same score; only its field order mattered (`z` before `x`, `y` after `rg`). |
| 1200 → 1121 | More hill climbing over the order of field stores and `gSPModifyVertex` calls from vertex 0 to the triangles. |

Why the 5087 → 2326 step works: loop.c (`scan_loop`) moves a user variable's set out of a loop even where it might not
run, if the variable is used only in its own basic block (`reg_in_basic_block_p`). The moved insns go just before the
inner loop's start, after the invariants hoisted for the guard. The target computes both rows last in the row set-up for
this reason. Written before the loop, they are computed first and take other registers. decomp-repair's
`loop_guard_value_sink` (RetroReversing/decomp-repair#3130) now proposes this move at every statement boundary of the guard.

Failed experiments that would otherwise be repeated:
- The image pointer as `const Img *`: the `hinfo` load is still not hoisted (8129).
- Two-step rows (`sy0 = 0x1E0; sy0 -= y >> 10;`): 7425 to 8668.
- The rows at the guard's top, before `gDPLoadTextureBlock`: 10859. Where in the guard they go matters.
- A statement-order grid over the row set-up (`th`, `dh`, `t`, `vtx`, `base`): no change from 5417.
- Every interleaving of the four vertices with the four `gSPModifyVertex` calls as whole statements: best 1625.
  Splitting vertices into fields and hill-climbing gave 1260.
- Every order of the vertex fields `y`, `z`, `s`, `t`, `rg`, `ba`: none beat the natural order.
- `gSPModifyVertex` written as direct stores without the macro's `_g` temporary: 6337.
- Triangle indices from the `vtx` counter instead of `base`: 18156.
- The display-list increment split off as a separate `D_801BE558++;`: no change, or worse.

What is controlled evidence and what is one function:

The row-sink step is one function (observation). The loop.c rule behind it is read from the 2.7.2 source.
`loop_guard_value_sink` reproduces the 2326 source exactly from the 5087 one: it is child 28 of 34.
The remaining 1121 is scheduling and reload-register order (t5/s5) around vertices 2 and 3, plus two swapped spill-slot offsets. It is not instruction
content. Statement order alone (hill climbing and annealing) has plateaued at 1121.
