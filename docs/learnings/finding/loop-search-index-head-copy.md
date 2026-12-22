---
title: a slot search's s16 index is read through an s32 copy taken at the loop head (SN GCC 2.7.2)
kind: finding
compiler: SN GCC 2.7.2 (sn-n64-272-0006), -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function looked like: two twin N64 player-state updates (957 and 1,029 instructions) that pick a free record
slot: `k = rand() % 7; while (p->rec[k].used != 0) k = k < 6 ? k + 1 : 0; start(p, arg, k);` with `s16 k` and 16-byte
records. The target sign-extends `k` once per test straight into `$a2` (`sll $v1, $v0, 16; sra $a2, $v1, 16`), indexes
with `sll $v1, $a2, 4`, and passes `$a2` to the call with no further extension. Written as above, GCC folds the
extension into the index (`sra $v1, $v1, 0xc`) and extends `k` again before the `jal` (`sll`/`sra $a2`).

The source change, and the measured result (fast_judge, then the app's compiler_experiments trial EXACT): an `s32 kk`
copied at the head of each test and used for the index and the call:
`for (;;) { kk = k; if (p->rec[kk].used == 0) break; k = k < 6 ? k + 1 : 0; } start(p, arg, kk);`
790 -> 0; `while (p->rec[kk = k].used != 0)` and `while (kk = k, p->rec[kk].used != 0)` judge the same. The twin
needed the same edit.

Failed experiments that would otherwise be repeated: `s32 k` with `(s16)` casts at the index and the call (1,975);
`s32 kk` assigned the result of the modulo and narrowed at each use (1,535); the step as an `if`/`else` (1,450);
`goto`, `do`/`while` and `for` forms of the same loop (790 or worse); the callee's parameter as `s32` (790).

What is controlled evidence and what is one function: verified on two twin functions of one game; the repair request is
on the repair list (a fresh local the rule engine cannot declare yet).
