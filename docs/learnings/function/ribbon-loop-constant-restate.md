---
title: a constant u8 colour component kept in the loop by restating it at the loop's end
kind: function
compiler: SN GCC 2.8.1 (sn-n64-281), -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64 -mno-check-zero-division
evidence: observation
date: 2026-12-09
---

What the function (or case) looked like and the exact compiler and flags:

An N64 ribbon effect, 612 instructions, still open. It draws four passes. In each pass:
- it transforms the points of a path;
- it writes four vertices per segment (loop 1);
- it colours them with `(red << 24) + (green << 16) + (blue << 8) + alpha` (an `if (vertexCount)` block, then loop 2).

The target's divisions are bare `div`/`mflo`, so the flags need `-mno-check-zero-division`. The target keeps `blue` (0xFF) in `$fp` and recomputes `andi $v0, $fp, 0xff; sll $v0, $v0, 8` inside loop 2 and the block before it. `red` and `green` are re-read from the stack (`lbu 0xE7($sp)`, `lbu 0xE8($sp)`), including reads whose results are never used.

The source changes, and the scores before and after (fast_judge with the flag added). Each change builds on the ones above it:
- start, the natural rewrite: 14104
- `RibbonVec seg[2]` instead of two separate vectors: 14409. A BLKmode local is 8-aligned, so the target's 0xA8/0xB4 pair has to be one array.
- each vertex written through a pointer local in nested blocks (`T *q0 = &v[i]; ... { T *q1 = q0 + 1; ...`): 11918. In the final source this makes no difference against plain `v[i + k].x` stores (both 7229). The gain was over `q1 = &v[i + 1]` (15054).
- `alpha -= alphaStep; t += tStep;` inside loop 1: 12248
- `volatile u8 red, green;`: 9119 (scaffolding; it gives the re-reads)
- `s32 passes = 4` assigned at the top of the function, before the join label of the float-to-u32 conversion, so cse keeps `div 360/passes` and the `beqz` entry test: 8474
- loop 2's stores in the same pointer blocks: 7229
- `blue = 0xFF;` again as the last statement of loop 2: **6878**

Why the last change works: `blue` is otherwise invariant, so loop.c hoists `zero_extend(blue) << 8` out of loop 2. The matching movable in the `if` block then sums the two lifetimes, and the outer loop hoists it as well. cse2 and reload then fold it into `ori 0xff00`. With a set after the reads, `loop_reg_used_before_p` keeps the set in the loop, so nothing computed from `blue` moves. decomp-repair family `loop_constant_restate` (#2847) offers this.

App judge (profile without the flag): 10844 saved. The candidates with the flag score worse there (10913) because of the `break 7` traps. Only an exact source can carry the per-function flag through `suggest`.

Failed experiments that would otherwise be repeated:
- the outer loop as a goto loop: 13054. Flow's loop-depth weighting changes, and the ribbon parameter takes `$fp`.
- loop 2 as a goto loop: 8364
- an inline `rgba()` helper: no change
- `u8 passes`: 9838
- `blue` set at the top of either loop instead of before it: no change (loop.c moves a set that comes before every read)
- restating at the end of both loops: 7252
- restating `red`/`green` too, with them non-volatile: 7370
- a dead colour statement in loop 1 (meant to give the unused reads): 8715
- loop 2 walked with an explicit `v += 4` pointer: 9368

Still different:
- The target spills `count` (0xFC) and keeps `blue` in `$fp`; ours does the reverse.
- The frame is 0x168 against 0x160. `red` sits at 0xE7, the last byte of a 4-byte slot (a promoted pseudo moved to the stack, or a spill slot), and `green` at 0xE8.
- The second, unused read of `green` in loop 2 is unexplained.

What is controlled evidence and what is one function: all of it is one function, measured with fast_judge. The loop.c account is read from this function's `-dL` dump and gcc-2.8.1 `loop.c` (`scan_loop`, `move_movables`). It is not a controlled test.
