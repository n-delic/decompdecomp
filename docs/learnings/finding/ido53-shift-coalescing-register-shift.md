---
title: IDO 5.3 vs IDO 7.1 shift-coalescing register shift on shared array index
kind: finding
compiler: ido-5.3
evidence: observation
date: 2026-12-14
---

## Case and compiler flags

A 44-instruction N64 display-list matrix helper (`func_80222F30` in an N64 project whose default profile was `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`) emitted a `gSPMatrix` command and incremented two parallel `s32[]` counters indexed by a shared `u16` global (`countA[idx]++; countB[idx]++;`).

Under `ido-7.1 -O2`, the first 31 instructions matched byte-for-byte, and the remaining 13 instructions differed only by a +1 temporary register shift starting at the index shift:

- Target (`ido-5.3 -O2`): `lhu $a1, ...; sll $t4, $a1, 2` followed by `$t5/$t8` (`lui`/`addiu`), `$t6/$t9` (`lw`), `$t7/$t2` (`addiu`/`sw`).
- Candidate (`ido-7.1 -O2`): `lhu $a1, ...; sll $a1, $a1, 2` (coalescing the shift destination into `$a1`), shifting every subsequent temporary down by one (`$t4/$t7`, `$t5/$t8`, `$t6/$t9`).

## Source change and measured results

1. Stripped dummy `if (1) {}` scaffolding, replaced raw byte-pointer display-list writes with the typed `Gfx *` `gSPMatrix(dl++, phys, flags)` macro, and replaced `s8 *` byte-offset arithmetic with typed `s32[]` array indexing: **85 → 65** under `ido-7.1 -O2` (exact judge, `fast_judge.py` and `compile_and_diff`).
2. Kept the exact same clean C source and switched the per-function profile to `ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712` via `compiler_experiments` + `suggest`: **65 → 0** (exact match).

## Failed experiments

Under `ido-7.1 -O2`, the following source spellings all failed to prevent in-place coalescing of `sll $a1, $a1, 2`:

- Explicit `u16 idx = gIdx;` or `s32 idx = gIdx;` local: **85** (allocating a local shifted earlier `$t0`/`$t1` registers as well).
- `arr[idx] = arr[idx] + 1;`, `*(arr + idx) += 1;`, and `*(s32 *)((u8 *)arr + (idx << 2)) += 1;`: all **65** (identical `sll $a1, $a1, 2`).
- Separate `s32 *p1 = &arrA[idx]; s32 *p2 = &arrB[idx];` pointers: **1570**.

## Scope of evidence

Observed on one 44-instruction N64 function (`func_80222F30`). Hypothesis: when clean C under `ido-7.1 -O2` matches all opcodes and frame layout but differs solely because `ido-7.1` coalesces a dead index register in place (`sll $r, $r, 2`) where the target allocates a fresh `$t` register (`sll $tN, $r, 2`) shifting all downstream temporaries by +1, probing `ido-5.3 -O2` with the same flags is a fast first check before attempting register-bump scaffolding.
