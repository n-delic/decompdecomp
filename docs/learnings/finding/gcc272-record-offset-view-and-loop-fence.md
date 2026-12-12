---
title: GCC 2.7.2: a byte-offset record view and a loop-end fence over a long record run
kind: finding
compiler: SN GCC 2.7.2 (sn-n64-272-0001) -G0 -mips3 -O2
evidence: controlled
date: 2026-12-12
---

What the function (or case) looked like and the exact compiler and flags:

A 565-instruction N64 rope update (SN GCC 2.7.2, `-G0 -mips3 -O2 -mgas -meb -mhard-float`). After a block that
picks a rope `i`, about a dozen statements read and write fields of one 0x344-byte record `D[i]` (speed products,
velocity updates with divisions and a square-root call), then three closing statements copy three velocity fields
into another struct. The target keeps one `i * 0x344` register over the whole run, hoists the last update's loads
above the previous update's store, and computes the index again for the closing copies.

The source change, and the measured result before and after (scores, the judge used):

The app's judge (`fast_judge`, the same compile and objdiff the app records), saved best 1949.

1. Every access written `D[i].f` (through `#define R D[i]`): 2044. cse.c only keeps the index product within its
   path (`PATHLENGTH` 10 branches, and every `x / 64` is a branch), so later statements multiply again; and sched.c
   compares two record accesses' offsets only when they use the same base pseudo, so loads stay below stores.
2. The run read through a byte offset: `off = i * (s32)sizeof(T);` then `(*(T *)((u8 *)D + off)).f` from the
   second speed product to the end of the block: 394 (from the first speed product: 774). The user variable is one
   pseudo over the whole run. Family: `record_offset_view_run` (decomp-repair).
3. The block's leading statements up to the closing copies inside `do { ... } while (0);` (on the 774 step): 104.
   The loop-end note stops cse, so the closing copies compute the index again, and the first scheduler makes the
   insn after the note depend on everything before it, so the copies stay below the run. Family:
   `block_head_fence` (decomp-repair). The fence on the 394 step gives 214: the two steps interact.
4. An unused `volatile s32` local (frame pad, scaffolding): 88, frame 0x88 as in the target, 24 rows left (the
   argument spill slots sit 8 bytes higher than the target's, and the registers of one clamp expression).

Failed experiments that would otherwise be repeated:

- A fence starting later in the block (424 to 834); a fence around the last update alone (1919).
- The byte-offset view on the last statement alone (1949); the closing copies through the view too (1742).
- A user variable for `d[0]` (139), `len` as an `s16` or `s32` local (104), the vy load into a local (1154).
- The table reads spelled through a pointer local, reordered, or with an inline `abs` (104 to 304).
- Moving the whole fenced run into a `static inline` helper (3944 to 4384).

The target's frame has three stack slots nothing reads: `(use (reg))` insns that combine.c's `distribute_notes`
leaves when a REG_DEAD note has no place, which make a pseudo live from the function's entry. Ours has two (the
first table read's address and the vy `+=` load). The third was not found; the volatile pad gives the size but
places its slot below the argument spills, where the target has it above.

What is controlled evidence and what is one function:

Each step was measured on one function with everything else held still. That cse's path length and the loop note
stop a run of record accesses is GCC 2.7.2's documented behaviour; that these two families find the steps on other
functions is not yet shown.
