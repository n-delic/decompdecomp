---
title: Byte stores of random results through a pointer, each in the next call's delay slot (KMC GCC 2.7.2 -O1)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O1 -fschedule-insns -fschedule-insns2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 131-instruction N64 save-state initialiser: a five-way `switch` on a `u32` slot; each arm fills a few bytes of a record
with `randomUpTo(3)` results in a counted loop, clears a strided byte column (`0x50 + slot * 0xC0 + i * 0x18`) and marks
the range dirty. Its profile was `-O2`; the app kept a closer attempt under `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O1
-fschedule-insns -fschedule-insns2` (345), and that per-function profile is what matched (applied with `suggest`).
The target: `jal randomUpTo; addiu $a0, $zero, 3; addiu $a0, $zero, 3; addu $s0, $s2, $s1; jal randomUpTo;
sb $v0, 0x405($s0)`; the column loop keeps its byte offset in `$v1` and steps it by `0x18` (no strength reduction at
`-O1`, so the step is in the source).

The source change, and the measured result before and after (scores, the judge used):

From the 345 source (m2c's temporaries `t1 = f(3); p = arg0 + i; p[K1] = t1; t2 = f(3); i++; p[K2] = t2; p[K3] = 0;`),
app judge (`fast_judge.py`) under the `-O1` profile:
- the pointer local dropped, each store through `(arg0 + i)[K]` and `i++` last: 345 -> 105 alone (the `addu $s0` then
  sits after the second `addiu $a0`). decomp-repair `sibling_block_local_split` finds it (three steps, one per arm).
- case 3's `t1 = f(3); t2 = f(3); arg0[0x43C] = t1; arg0[0x43B] = t2;`: the first store goes before the second call
  (`arg0[0x43C] = t1; t2 = f(3);`, or the calls written in the stores), since the target stores the first `$v0` in the
  second `jal`'s slot: 345 -> 240 alone, 105 -> 0 with the first. decomp-repair `call_slot_store_before_call`, site 3
  (#4325).
The written-out source: `(arg0 + i)[0x405] = randomUpTo(3);` etc. in `for` loops, the column loop as
`for (i = 0, off = arg1 * 0xC0; i < 8; i++, off += 0x18) { (arg0 + off)[0x50] = 0; }`, judged 0 at once.

Failed experiments that would otherwise be repeated:

- `arg0[i + 0x405] = ...` (index form): the `addu` takes `$s1, $s2` the wrong way round; `(arg0 + i)[K]` gives the target's.
- The column as `arg0[arg1 * 0xC0 + i * 0x18 + 0x50]`: recomputes `i * 0x18` each pass at `-O1` (3080).
- Keeping `p = arg0 + i` but moving it or `i++`: 240 (no change from the case-3 edit alone).
- The pinned library's prove_chain from 345, `--max-judged 0`: 105, then no child of 1641 improved.

What is controlled evidence and what is one function:

One function. The `-O1` profile was the app's own recorded closer attempt; under the function's old `-O2` profile the
same edits do not apply (2295).
