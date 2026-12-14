---
title: SN 2.8.1 task start wants a subset of record members volatile, the fence opened
kind: function
compiler: sn-n64-281 -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: verified
date: 2026-12-14
families: volatile_symbol_field_store
---

What the function (or case) looked like and the exact compiler and flags:

A 21-instruction N64 leaf-ish routine that clears a scalar flag, stores its parameter into a big record
(`D_x.m2210 = arg0`), and if the record's busy word (`m2208`) is 0 sets a started word (`m220C = 1`) and calls the
RSP task load and start routines with the parameter. SN GCC 2.8.1, flags above. Target signs: the prologue's
`sw $ra`/`sw $s0` scheduled after the record's `lui/addiu`, `move $s0,$a0` just before the `bnez`, and
`sw $v0,0x220c($v1); jal load; nop` (an empty call delay slot: the store is volatile, so reorg will not take it).

The source change, and the measured result before and after (scores, the judge used):

fast_judge, then the app's compile_and_diff. Saved best (plain record, body in a `do { } while (0);` fence): 340.
- `m220C` store through `*(volatile s32 *)&`: 180 (fills the call slot correctly).
- plus `D_x` scalar flag store volatile and `m2208` read volatile, fence opened: **0**.
The `m2210` store (from the parameter) must stay plain.

Failed experiments that would otherwise be repeated:

- Whole record `volatile` (the `m2210` store pinned too): 1010. Only the `m220C` store volatile and no fence: 560.
- Any of the three volatile edits with the fence kept: 180 or 340; the fence pins the prologue copy early.
- Flag + `m2208` volatile, `m220C` plain: 160. Pointer local for the record, `t = arg0` copies, fence moves: 180/330.
- KMC gcc 2.7.2 and SN `-mfp32`: no better (1700 / same).

What is controlled evidence and what is one function:

One function. decomp-repair `volatile_symbol_field_store` now offers per-member volatile subsets of a typed record
with the stored scalar globals volatile and the fences opened (`typed_children`); its fourth child is exactly the
match from the saved best.
