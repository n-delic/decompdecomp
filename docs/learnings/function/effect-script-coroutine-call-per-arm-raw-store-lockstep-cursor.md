---
title: An effect script coroutine 14827 -> 0: one call per arm, raw stores past MEM_IN_STRUCT, inline loop bounds, a lockstep cursor as an index
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-07
---

What the function (or case) looked like and the exact compiler and flags:

An N64 game's 525-instruction effect script (KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2 -g`): a coroutine that
spawns up to 16 effect objects in a row (`waitFrames` between them), sends sparks from them for `count * 4` frames,
launches them one every four frames, then gives each an orbit record. Frame 0x208: `Effect *objs[16]` at 0x20,
`Vec3 pos[16]` at 0x60, `f32 delta[3]` at 0x120, a 64-byte `Mtx` at 0x130 (struct copied into each spark task's data
by a 16-bytes-per-turn block-move loop), `f32 out[3]` at 0x170; the u16 `isNew` lives in reload's spill slot 0x186.
The saved best was m2c's draft at 14827 with the wrong parameter list (the function takes four: `$a0` is unused).

The source change, and the measured result before and after (scores, the judge used):

| step | edit | score |
| --- | --- | --- |
| 0 | m2c draft, saved best | 14827 |
| 1 | plain C from the target: 4 parameters (`s32, f32 *target, u16 count, u32 bit`), typed `Effect`/`SparkData`/`OrbitState` records, struct copies (`data->mtx = mtx; data->pos = pos[idx];`), the callees' real names, `extern Vec3 gEffectOriginX` (the target keeps one base register for x, y, z) | 4964 |
| 2 | the `count >= 2` test written that way round (the then-arm is the fall-through) | 3757 |
| 3 | **one `spawnSpriteGroup(...)` call per arm** instead of a `list` variable: cross-jumping merges the three calls' tails, leaving each arm's own `$a0`/`$a1` loads, as in the target | 1347 |
| 4 | `isNew = 1;` before `count = 1;` | 1337 |
| 5 | **`*(f32 *)((u8 *)e + 0xE4) = 1.0f` instead of `e->scaleY = 1.0f`**: a struct member store is MEM_IN_STRUCT, which GCC 2.7.2's alias test treats as unable to alias a fixed scalar global, so sched1 hoisted the next `D_800BFE80` load above both stores; the target keeps the load after them. `extern f32 D_800BFE80[]` read as `D_800BFE80[0]` (decomp-repair `unsized_extern_array`) has the same effect from the other side | 602 |
| 6 | `for (i = 0; i < count * 4; i++)` instead of `n = count * 4;` before the loop (the target computes the guard in `$v0` and copies it to the saved register) | 492 |
| 7 | `objs[launched++]->frames = ...` instead of `(*cursor++)->frames = ...` beside `launched++` (decomp-repair `lockstep_cursor_index`) | 467 |
| 8 | the launch counter is the earlier loops' `i` (the target keeps it in `$s1`, as all the other loops' counters) | 397 |
| 9 | the third loop's limit `count * 4 + 0x1A` written in the `while`, not a local before the loop: loop.c then moves it after the block-move end address, so the spill slots come out in the target's order (0x194 end address, 0x19C limit) (`shared_value_inline` finds it) | 60 |
| 10 | `sinceLast++; frame++;` (the target increments the frame counter last, beside its test) (`typed_member_slide` found an equivalent) | 0 |

prove_chain `--families all` from step 8 reaches 0 by itself (`shared_value_inline`, then `typed_member_slide`).
From step 4 it reaches 250 with a 1500-variant cap: it finds step 5 (as `unsized_extern_array`), but not steps 7
and 8 together until `lockstep_cursor_index` exists.

Failed experiments that would otherwise be repeated:

- `e->scaleX = e->scaleY = 1.0f` (one store chain): 1337, the same as two member stores; only the raw (non-struct)
  store or the array-typed global moves the load.
- `while (++frame < count * 4 + 0x1A)`: 330, worse than the separate increments.

What is controlled evidence and what is one function:

One function. The MEM_IN_STRUCT reading is a hypothesis from GCC 2.7.2's `true_dependence` (alias.c) that fits the
measured schedule; it was not traced in the dumps.
