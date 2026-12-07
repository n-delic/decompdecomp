---
title: a results screen 16546 -> 0 (plain rewrite, element-0 views of scalar globals, compare sides, giv hoist order)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-07
---

What the function looked like: a 584-instruction N64 menu results screen (KMC GCC 2.7.2, the project's usual
`-G0 -mips3 -mgp32 -mfp32 -O2 -g`, no profile change). Once per menu it spawns four slot sprites, one sprite per
player, a 4 x players grid of per-round scores with their column totals, the totals row, three captions and a blinking
task; every frame it counts a timer and, on a button or a timeout, records the choice and copies a 9-word record.
The saved best was m2c's draft at 16546 after 100 attempts by three agents.

The source change, step by step (app judge, `fast_judge.py`; each row on top of the previous one):

| edit | score |
| --- | --- |
| plain C from the target: struct copies of the two 5-word sprite descriptors, `for` loops, `(f32)(u32)` offsets, a typed `PadState` table | 16546 -> 8297 |
| sprite ids as the target's literals (`i + 0xFE15`, `0xFE29`), not `i - 0x1EB` | 6515 |
| the row y kept in the slot loop's float local (`y = 59.0f`), x computed before the two stores | 5820 |
| one `u16 id` per call pair | 5530 |
| `gMenuChoice[0] = ...`, `gSelectedSfxSlot[0] = ...` on array declarations (the stores stay above the table loads) | 4130 |
| totals row: `id` local, `.c` before `.d` | 3575 |
| `spawnSpritePos(u16, ...)` (the `andi` comes from the prototype), `(&D_800C00E8)->w[k] = (&D_800C0C80[p])->w[k]` | 2200 |
| outer loop `i`, inner loop `j` (the target's `$s3` is the counter every top-level loop shares) | 2015 |
| `i * 4 + (u16) (j + 0xFE3D)`: `i * 4` first in the RTL lives long enough for the inner loop to hoist it (the target's spilled copy at `0x7c($sp)`), the constant stays out of the outer giv | 1355 |
| the slot loop's `slot` written as the inner counter `j` (one pseudo, the target's `$s2`) | 1085 |
| `for (i = 0, y = 50.0f; ...)` | 1025 |
| the id expression written at both calls (no `id` local) with `rowId = i * 4;` before them, `rowId + (u16)(...)` | 930 |
| `if (gMenuChoices[i][j] > best)` for `if (best < gMenuChoices[i][j])` | 770 |
| `extern u8 gNumPlayers[];`, every read `gNumPlayers[0]` | 0 |

Why the last two (hypotheses from GCC 2.7.2's sched.c and alias test, not traced line by line): with a plain
`u8 gNumPlayers` the loop test's `lbu` is a fixed scalar that a store to the stack array `totals[j]` cannot alias
(`MEM_IN_STRUCT_P`), so sched1 floated the counter and the x-offset giv increments above the two calls of the body;
as `gNumPlayers[0]` the load is in-struct, depends on the `sh`, and the tail stays in the target's order (lhu, lhu,
`addiu $s4, 0x23` in the load stall, addu, sh, lbu, j++). The flipped comparison puts the element load before the
index shift that cse shared with `totals[j]`, the target's `lh $a1, ($s1); sll $s5, $s2, 1` (sched.c breaks equal
priorities by original order).

Library: `scalar_global_array_view` (already in decomp-repair) takes 930 -> 160 or 770 -> 0; the comparison flip is
the new `local_compare_element_swap` (decomp-repair), so the chain from the 930 source reaches 0 by itself.

Failed experiments that would otherwise be repeated: `do { totals[j] += ...; } while (0);` as a scheduling fence
reached 250/90 but its LOOP_END note anchors the x-offset giv increment after the store (the target has it in the
load stall); a fence around the calls instead makes the inner loop non-innermost and loop.c strength-reduces `j*2`
(1310-1760); a flat `gMenuChoices[i * 4 + j]` (8531-8891); a row pointer `row = gMenuChoices[i]` (3085); a separate
sprite local per loop (no change); `(u16)(j + 0xFE3D) + i * 4` (2007: `i * 4` is then not hoisted).

What is controlled evidence and what is one function: one function, every score from the app's own judge; the
final source matched in the app (`compile_and_diff`, byte-identical, 584 instructions).
