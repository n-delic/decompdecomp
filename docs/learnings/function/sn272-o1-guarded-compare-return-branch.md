---
title: A guarded compare returned as a value, written as constant returns (SN GCC 2.7.2 -O1)
kind: function
compiler: sn-n64-272-0001 -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-05
---

What the function (or case) looked like and the exact compiler and flags:

An N64 racing game's 11-instruction leaf, SN GCC 2.7.2 (`sn-n64-272-0001 -G0 -mips3 -O1 -mgas -meb -mhard-float`):
`lui v1; lw v1 (global pointer); beqz v1; move v0,zero (slot); lui v0; lw v0 (same global again); lbu; xori 4;
sltiu 1; jr ra; nop`. The pointer is read twice, so the global is `u8 * volatile`. The guard's pointer is in `$v1`.

The source change, and the measured result before and after (scores, the judge used):

```c
if (D != NULL) { return *D == 4; } return 0;          /* 15: guard pointer in $v0 */
if (D != NULL && *D == 4) { return 1; } return 0;      /* 0 */
if (D != NULL) { if (*D == 4) { return 1; } } return 0; /* 0 */
```

Judged with `fast_judge.py` and confirmed by the app's `compile_and_diff` (matched, linked bytes identical).
Hypothesis from the `-da` dumps (not checked in the compiler source): returned as a value, the compare's pseudo and
the guard pointer are both local to their blocks and local-alloc gives the pointer `$v0`; written as two constant
returns, jump.c's store-flag pass rebuilds the same `xori; sltiu`, but the 0 is in the return register before the
branch, so the pointer avoids `$v0`. decomp-repair family `guarded_compare_return_branch` emits both spellings.

Failed experiments that would otherwise be repeated:

- `?:`, `&&` as a value, early `return 0` first, `!D`: 210. `s32 ret = 0; if (D) ret = *D == 4; return ret;`: 380.
- `ret = 0; if (D) { if (*D == 4) ret = 1; }` (flag local, not returns): 380.
- Nested value return with its own `return 0;` inside the guard: 210 (the shared tail return matters).
- A global (cross-block) pointer local reassigned before the deref: 175/225, pointer in `$v1` but the reload too.
- Splitting `ret = *p; ret = ret == 4;` to raise the result's allocation priority: fixes the first block (15) but
  the reload then lands in `$v1`.
- Non-volatile global: CSE drops the reload (205-610). Other compilers (KMC 2.7.2, SN 2.8.1, other SN 2.7.2 builds,
  -O2): no better than 15.

What is controlled evidence and what is one function:

One function; both exact spellings measured on it. The family's unit tests are made-up C.
