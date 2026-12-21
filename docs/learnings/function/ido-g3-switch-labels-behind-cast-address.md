---
title: IDO -O1: a hand-cast absolute address hid two exchanged case labels, and only -g3 with both fixed is exact
kind: function
compiler: ido-7.1 -g3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

A 78-instruction N64 countdown handler: a guard on a halfword that changed, a `switch` with an eleven-entry jump table
whose arms call one function, and the halfword stored back. Exact with `ido-7.1 -g3 -O1 -mips1 -G 0 -non_shared
-Xcpluscomm -Wab,-r4300_mul -woff 649,838,712` (`ido-5.3` with the same flags too).

The source change, and the measured result before and after (scores, `fast_judge.py`, then the app's own judge):

- Saved best, fitted to `ido-5.3 -O1 -mips1` without `-g3`: 75. It reads the halfword as `*(s16 *) 0x8019DF0E`, which
  takes one more temporary and shifts every register by one, and has the last call under `case 10:` with `case 11:` empty.
- The address as an extern (`extern s16 D_8019DF0E;`): 1030 without `-g3` (the assembler moves the prologue), 600 with it.
- `case 10:` empty and the call under `case 11:` as well: **0**. The judge prints this as "Linked jump-table differences".

Failed experiments that would otherwise be repeated:

- The extern alone looks far worse than the cast under either profile, so a search that takes one step at a time never
  leaves 75. The 15 register rows on screen were not the real mistake: the diff's data line (the jump table) was.

What is controlled evidence and what is one function:

One function. decomp-repair has both steps: `prove_chain.py --families absolute_address_symbol,linked_switch_labels
--combine 8` with the whole flag set goes 75 -> 0 as one combined step (without `--combine` it stops at 75).
