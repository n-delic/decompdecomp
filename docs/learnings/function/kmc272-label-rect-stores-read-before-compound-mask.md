---
title: A label rect's stores that read the actor's height go before the stores that read its width and mask its flags (KMC GCC 2.7.2 -O2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

A 163-instruction N64 menu-label actor update, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2` (the function's own
profile). It calls a flag setter first, then switches on `flags & 0xF` through a 16-entry jump table: arm 15 sets a
callback and refreshes, arm 0 centres the label, arms 1-6 fade it, arm 7 does nothing, and the default arm (8-14)
lays out the label's rect through raw-offset stores and refreshes. A matched 76%-similar twin a few functions later
(`find_similar`) has the same shape with other constants.

The source change, and the measured result before and after (scores, the judge used):

All scores from `fast_judge.py` (the app's judge-worker), the last confirmed by the app's `compile_and_diff` (0).

1. m2c's draft (gotos to a shared refresh tail, a `var_v0` tail for one global): 2520.
2. A typed rewrite in the twin's spelling (`*(s16 *)((s8 *)arg0 + K)`, the arms in code order 15, 0, 1-6, 7,
   default, `if`/`else` in place of the gotos), the default arm's stores written in the order the target emits
   them: 900. Every remaining row was in the default arm: the two `lhu 0x16` loads and their `sh 0x1C`/`sh 0x1E`.
3. The two stores that read the height (`+0x16`) moved above the store of `+0x14 - 1` and the flag mask:
   ```c
   *(s16 *)((s8 *)arg0 + 0x20) = 0;
   *(s16 *)((s8 *)arg0 + 0xE) = 0xA5 - (*(s16 *)((s8 *)arg0 + 0x14) / 2);
   *(s16 *)((s8 *)arg0 + 0x1C) = *(s16 *)((s8 *)arg0 + 0x16) >> 1;
   *(s16 *)((s8 *)arg0 + 0x1E) = *(s16 *)((s8 *)arg0 + 0x16) - 1;
   *(s16 *)((s8 *)arg0 + 0x22) = *(s16 *)((s8 *)arg0 + 0x14) - 1;
   *(s32 *)((s8 *)arg0 + 0x2C) &= 0xF;
   ```
   0. The scheduler emits `sh 0x22; sw 0x2C` before `sh 0x1C; sh 0x1E`, so the target's order is not the source's.
   Applied to m2c's draft, the same move takes 2520 to 1525 (the rest is the draft's goto tails).

Failed experiments that would otherwise be repeated:

- The `0xE` and `0x20` stores exchanged: 900 (no effect). A block-local `s16 x` for the `0xE` value: no effect.
- Only `0x1C` moved up by two: 645; then `0x1E` up by two: 0. A one-line slide chains there too.
- `0x1C`/`0x1E` widened to `(s16)(*(u16 *) ... << 16) >> 17` and `*(u16 *) ... - 1` in emitted order: 975.
- `prove_chain.py --families all` on the 900 source: nothing better in the 400 judged (cap; 636 children).
  `store_pair_move` (decomp-repair `sunk_store_pair_order`) offers this exact pair move, but its store parser refuses
  a compound assignment (`&=`), so its walk stops at the mask and no child crosses it; `adjacent_cast_store_swap` only
  reads `*((T *)` with a `(char *)` base. Queued for a builder (repair request 1798027538-a979).

What is controlled evidence and what is one function:

One function. Each move was judged alone and together; the final source is byte-identical in the app.
