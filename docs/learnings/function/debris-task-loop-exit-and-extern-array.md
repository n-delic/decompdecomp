---
title: debris task loop exit and extern array
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-07
---

What the function (or case) looked like and the exact compiler and flags:

A 352-instruction N64 task function in an overlay (KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2 -g`): spawn an effect
and an actor, wait each frame until a skeleton reaches an animation frame, put the actor in the first free entry of an
8-entry table, aim it at a point read from three adjacent float globals, then a physics loop until it lands. The m2c
draft never compiled (wrong symbols: overlay data named as offsets from an unrelated function).

The source change, and the measured result before and after (scores, the judge used):

1. Hand rewrite of the draft as plain C (`fast_judge`): typed actor/effect records, float arguments in integer
   registers as `f32` prototype parameters (`initTrackTiming(actor, 5120.0f, 0.0f, 30, 0, 5)`), the overlay data
   as its own `D_` externs, `u8` returns where the target has `andi 0xff`, the constant `0x42CCCCCD` is `102.4f`
   (not 100). 2623 -> 2323 after the constant.
2. The table search written inside the wait loop's exit:
   `while (1) { ...; if (!(seq != X || frame != 7)) { for (i...) { if (!T[i]) { T[i] = a; break; } } break; } }`
   instead of `do { ... } while (...); for (...)`. The target loads the table's address into a saved register
   before the wait loop and leaves one wait-loop table address and the constant 7 inside it: 2323 -> 900.
3. `extern f32 D_80123534, D_80123538, D_8012353C;` read as `extern f32 D_80123534[3];` (`D_80123534[2]`): the
   target computes `-(z * 5.0f) / 4.0f` after the three velocity stores through the actor pointer; the scalar read
   was hoisted above them. 900 -> 0, recorded matched by the app.

Both steps are decomp-repair families now: `wait_loop_exit_block` and `scalar_extern_run_array`
(RetroReversing/decomp-repair#2730), proven as a chain from step 1's source.

Failed experiments that would otherwise be repeated:

- A local `slots = D_80123550` set at the top (to imitate the early table address): 2323, two extra saved registers.
- The three floats as members of one record extern at `D_80123530` with the flag, counter and table: fixed the
  velocity order but CSE then based every other access on one register (1220).
- `neighbour_symbol_rebase`'s `*(f32 *)((char *)D_80123534 + 0x4)` neighbours: 900, no change.

What is controlled evidence and what is one function:

One function. The alias reading of step 3 (array element `MEM_IN_STRUCT_P` versus a scalar global) is a hypothesis
from the output, not traced in cc1.
