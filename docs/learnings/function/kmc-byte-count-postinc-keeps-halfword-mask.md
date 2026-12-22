---
title: A byte count read through p++ into a u16 keeps the target's andi 0xFFFF (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

An N64 racing game's run-table walker (55 instructions, KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2`). It reads a
count byte from a table, passes the bytes after it and the count to a run expander, and loops over the expanded
entries. The only differing row was one missing `andi $s0, $v0, 0xFFFF` right after the `lbu $v0, 0($a0)` of the count
(registers of the load followed from it). m2c wrote the count `s32 n; ... n = *p & 0xFFFF; f(p + 1, n, buf, 0);`.

The source change, and the measured result before and after (scores, the judge used):

`u16 n;` and `n = *p++; f(p, n, buf, 0);`, both together: 105 -> 0 (`fast_judge`, then the app's `compile_and_diff`).
The cc1 dumps say why: the byte is loaded into the halfword local (`zero_extendqihi2`) and widened to a word for
the call (`zero_extendhisi2`); with the post-increment the pointer's step `p = p + 1` is emitted between those two
insns, so combine cannot merge the load into the widening (it would move a read of `p` past the set of `p`), and the
widening is left as `andi 0xFFFF`. Without the step the two are adjacent and combine folds them into one `lbu`.
decomp-repair rule `byte_count_postinc_narrow` (#4059) offers the pair as one child.

Failed experiments that would otherwise be repeated:

All 105, every one compiling to the same instructions: `u16 n` with `& 0xFFFF` or without it, a `u16` copy for the
loop bound, `(u16) *p`, `(u16)(s16) *p`, `s32 b = *p; n = b & 0xFFFF;` (and `u32`/`u16` variants), `((s32) *p) &
0xFFFF`, bit-field reads of the byte, `(*(u32 *) p >> 24) & 0xFFFF`, and `s32 n = *p++;` (the step without the narrow
local). Worse: `*(u16 *) p >> 8` (400: an `lhu`), a `volatile u8` read (200), a `u16 key` loop bound (240).
`prove_chain --families all` judged 400 of 916 children with no improvement, and no family of decomprepair 0.6.1123
offered the step or the narrow count.

What is controlled evidence and what is one function:

One function; the mechanism (a set of the load's address register between the narrow load and its widening blocks
combine) is read from this function's `.rtl` and `.combine` dumps, not from combine.c's source.
