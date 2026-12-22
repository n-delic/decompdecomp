---
title: A ring-buffer push matched under its look-alike's SN 2.7.2 profile, with the index scale written as a shift
kind: function
compiler: sn-n64-272-0004 -G8 -mips2 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 23-instruction ring-buffer push in an N64 racing game whose project compiler is KMC GCC 2.7.2
(`-G0 -mips3 -mgp32 -mfp32 -O2`): `if (((W + 1) & 0x3F) != R) { Q[W] = arg0; W = (W + 1) & 0x3F; }` with `W` a
volatile `u16` (read three times) and `Q` a `u16` table. The target builds the table's address in a register,
`lui $v1, %hi(Q); addiu $v1, $v1, %lo(Q); sll $v0, $v0, 1; addu $v0, $v0, $v1; sh $a0, 0($v0)`. KMC GCC folds
`%lo(Q)` into the store (`lui $at; addu $at, $at, $v0; sh $a0, %lo(Q)($at)`) for every spelling tried. Its 96%-similar
look-alike in the same unit, a message-queue push, was already matched under the per-function profile
`sn-n64-272-0004 -G8 -mips2 -O2`, while the neighbours by address are all KMC.

The source change, and the measured result before and after (scores, the judge used):

- `*(u16 *)((W * 2) + (u8 *)Q) = arg0;` under KMC: 320; `Q[W] = arg0;` under KMC: 1080 (the third read of `W`
  is scheduled above the store).
- The same byte-sum source under `sn-n64-272-0004 -G8 -mips2 -O2`: 35, seven register rows (the index and the
  table's address in each other's registers).
- `(W << 1)` for `(W * 2)` under SN-0004: 0, in either operand order of the sum (`(u8 *)Q + (W << 1)` too). The app's
  `compiler_experiments` trial was EXACT and `suggest` applied it. The look-alike's own C had `<< 2`.
- decomp-repair rule `byte_sum_index_shift` (#4120) offers the shift; the twin-profile trial is on the repair list.

Failed experiments that would otherwise be repeated:

- Under KMC: a base pointer local set inside the guard (folded again, 320); set before the guard (the `la` hoisted
  above the compare, 405); `u16` parameter (320); `Q + W` pointer form (1080).
- Under SN-0004: `Q[W] = arg0;` scores 815 (an extra `move $a1, $a0` in the branch slot and a hoisted re-read).
- The saved best of 205 read an uninitialised pointer (`temp2`); it was not a lead.

What is controlled evidence and what is one function:

One function. The `* 2` versus `<< 1` difference was isolated with every other byte equal (35 -> 0), and the
operand order was varied with no effect. Which pass gives the product the other register assignment was not traced
(hypothesis: the multiply expands through a different pseudo, which changes the allocation order).
