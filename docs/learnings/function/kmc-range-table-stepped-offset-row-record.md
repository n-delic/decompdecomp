---
title: a byte offset stepped by 8 from row * 0x28 over two adjacent words is a [][5] record table indexed by the loop counter (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

An N64 racing game's range test, a 33-instruction leaf, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2` (the project's
profile, unchanged). It picks a row from a signed byte global (plus 0x10 when the second argument is set) and returns 1
when the first argument lies in any `[lo, hi]` pair of that row, 0 otherwise. The saved best (the m2c draft, 125) read the
pairs through a byte offset over two adjacent symbols, `off = row * 0x28; ... *(s32 *)((u8 *)&D_800D4798 + off)`,
`*(s32 *)((u8 *)&D_800D479C + off)`, `off += 8`, in a `while (1)` that steps the counter before the test, returned the
counter at the exit (the target has `move $v0, $zero`) and kept an unused `u8 __repair_frame[8]` for the target's 8-byte
frame. The non-register rows: the target loads the count into `$v0` and copies it (`blez $v0; move $a1, $zero; move $a2,
$v0`), ours loads it straight into `$a2`.

The source change, and the measured result before and after (scores, the judge used):

The app's exact judge (`fast_judge.py`, then `compile_and_diff`):
- `return 0` at the exit: 125 -> 120 (decomp-repair `return_local_target_zero` has it).
- the pairs as one record table, `typedef struct { s32 lo; s32 hi; } Range; extern Range D_800D4798[][5];` read as
  `D_800D4798[row][i].lo` / `.hi` with the counter's step moved below the test, in m2c's own loop: 125 -> 5, and with
  `return 0` 0 (still with the frame pad).
- the source as written: `for (i = 0; i < D_800E3D44; i++) { if (arg0 >= T[idx][i].lo && T[idx][i].hi >= arg0) return 1; }
  return 0;` with no pad: 0. The pre-test `for` gives the 8-byte frame by itself.

Repair request 1797901863-4f92 (`stepped_offset_row_record`) asks for the record-table child; no family of decomp-repair
main (977fd671, 95 `propose` children on the 120 state) or of the pinned v0.6.716 (prove_chain, all families) offered it.

Failed experiments that would otherwise be repeated:

All with `return 0`: the frame pad dropped from the while(1) record form 1100; `if (G > 0) do { } while (i < G)` with
`T[idx][i]` 1100; a flat `Range T[]` read as `T[idx * 5 + i]` in the `for` 430; the `for` with m2c's byte offsets kept 295.
The 2D subscript is what puts the bound in `$v0` and the row product (`sll; addu; sll`) where the target has them.

What is controlled evidence and what is one function:

One function. The loop-form and table-form scores are controlled variants of one source (only the named part changed).
