---
title: a loop's lost i += 1, printed as %lo(D_80000001)
kind: finding
compiler: gcc-2.7.2-kmc
evidence: verified
date: 2026-12-23
---

A 172-instruction particle spawner, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2 -g`. A float-to-u32 conversion
(`lui $v0, 0x8000; or`) and, far below it, the loop's `addiu $s1, $s1, 1` were listed as `%hi(D_80000001)` and
`%lo(D_80000001)`, although the registers differ. m2c then drops the step: the draft has only
`i &= -((u32) i < 20U);` (from `i++; i = i < 20 ? i : 0;`, `addiu; sltiu; negu; and`).

Put `i += 1;` back before the mask, and write the conversion arms (which also copied the result to a second local)
as `(u32) f`. decomp-repair rules `m2c_lost_step_before_wrap_mask` and `float_unsigned_arms_common_copy`; with typed
records for the two tables the judge recorded 0 (verified, one function).
