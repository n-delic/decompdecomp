---
title: a cursor function's saved old cursor values are s32 locals, declared in the target's load order (SN build 0006)
kind: function
compiler: SN GCC 2.7.2 (sn-n64-272-0006) -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

A 170-instruction N64 menu cursor function: it reads a flag word from a `u16 [][3]` table at the two cursor globals
(both `s16`), and when the flags allow the requested move it steps the cursors in a `switch` on the move mask (`++`/`--`
on the globals, a debug `break 1,1` in `default`), then either puts both cursors back to their old values (the new slot
is empty) or reloads two reference tables for the old and new slot and stores the new slot's id. The prologue loads one
cursor with both `lh` (the old value, kept in a register for the restore and the table index) and `lhu` (the in-place
step), the other cursor's `lui` first. The saved best was m2c's shape tuned under build 0004 (4477; 5642 under 0006).

The source change, and the measured result before and after (scores, the judge used):

A plain rewrite under 0006 (app's judge, `fast_judge.py`):

| edit | score |
|---|---|
| plain rewrite, `if (!(flags & mask)) return 0;` first | 3475 |
| `if (flags & mask) { ...; return 1; } return 0;`, the old slot read into a local before `if (load)` | 1695 |
| the two old-value locals `s32` instead of `s16` (each alone: 325 and 1250) | 40 |
| the two declarations swapped, so the cursor whose `lui` comes first is read first | 0 |

- An `s16 old = gCursor;` local is an HImode copy: CSE gives it the same load as the global's `gCursor++` (`lhu`) and
  widens it with `sll`/`sra` at each use. An `s32` local is a `sign_extend` of the memory, a different expression, so it
  keeps its own `lh` and the step keeps its `lhu`, as in the target.
- The two initialised locals are loaded in declaration order, `lui`s included; the wrong order only swaps registers.
- Under 0004 the matching source scores 6815: profile change to 0006 applied through an exact `compiler_experiments`
  trial.

decomp-repair rules (#3946): `narrow_global_snapshot_widen` (the `s32` locals, guarded on both `lh` and `lhu` of the
global) and `global_snapshot_load_order_swap` (the declaration order, guarded on the target's first `%hi`).

Failed experiments that would otherwise be repeated:

`prove_chain --families all` from the 1695 source stalls at 805 (`copy_sink_after_call`, `initializer_placement`,
`arm_head_widen`, `statement_into_next_block`); `adjacent_init_swap` swaps only constant initialisers.

What is controlled evidence and what is one function:

One function; each step judged by the app's own judge, the last one exact in the app.
