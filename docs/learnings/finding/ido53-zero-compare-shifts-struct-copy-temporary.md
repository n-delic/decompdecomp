---
title: IDO 5.3 -O1: `if (x != 0)` before a struct copy gives the copy another temporary than `if (x)`
kind: finding
compiler: ido-5.3 -g3 -O1 -mips1 -G 0 -non_shared
evidence: verified
date: 2026-12-21
---

## Symptom

A 30-instruction N64 leaf copies two three-word records, each behind a flag test. Every instruction and the frame are
right under ido-5.3; ten register rows are left. The copy's middle word is in `$t8` where the target has `$t9`, and
every later temporary is one behind:

```mips
beqz $t6, ...
lw $at, 0x10($a0)
lw $t9, 0x14($a0)      # ours: $t8
sw $at, 0x34($a0)
```

## Fix

Write the truth tests without the compare: `if (G)`, `(A) && (B)`. 50 -> 0 with both tests changed; the first alone gives 10.
The compare emits no instruction of its own. That it leaves one expression temporary less taken is read from the output,
not from the compiler's source.

A word copy through `$at` is IDO 5.3: ido-7.1 uses `$t8`/`$t7` for the same copy (90 there, no spelling moves it).

## Tried without effect (all 50)

About 40 spellings of the copy: struct members, casts from `u8 *`, `s32 *` and `s32`, array rows, `*&`, `volatile`, a
union record, `do { } while (0)`, a comma expression, a ternary. Pointer locals are far worse (2717, 2862): they are stored.

decomp-repair rule: `truth_test_zero_compare_drop` (#3895).
