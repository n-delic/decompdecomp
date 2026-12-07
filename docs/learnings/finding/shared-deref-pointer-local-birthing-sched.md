---
title: Shared pointer local suppresses sched.c birthing_insn_p on repeated *M2C_FIELD stores
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-06
---

What the function (or case) looked like and the exact compiler and flags:
A 105-instruction N64 sprite-slide spawner compiled with `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g`.
After switching from the m2c `s32`/`s16` `do`-`while` loop to `s16 i; for (i = 0x101; i < 0x1FE; i++)` (330 -> 60 under `-O2 -g`), only one instruction order pair differed in the loop body: `lw $v1, 0x24($v0)` (loading the `s32 *` pointer from the `createEffectTask(...)` return value) was scheduled *after* `addiu $a0, $zero, 6` (argument setup for `waitFrames(6)`), whereas the target had `lw $v1, 0x24($v0)` before `addiu $a0, $zero, 6`.
Dumping `sched` (`passes.py --flags=-g --sched-verbose`) showed `lw $v1, 0x24($v0)` had priority `7f000001` (`birthing_insn_p` in `sched.c` because its destination pseudo was set only once), which caused backward scheduling to launch it at T-5 ahead of `addiu $a0, $zero, 6` (priority 1, pushed to T-6).

The source change, and the measured result before and after (scores, the judge used):
Declared a single function-scoped `s32 *ptr;` and assigned `ptr = M2C_FIELD(createEffectTask(...), s32 **, 0x24); *ptr = ...;` at all four call sites (three `if` blocks plus the `for` loop body). Because `ptr` is then a multi-set pseudo, `sched.c` no longer applies the `birthing_insn_p` boost to `lw $v1, 0x24($v0)`.
Measured with the app's judge (`fast_judge.py` and `compiler_experiments` / `suggest`): 60 -> 0 (exact byte-for-byte match).
Automated as the Rust-only `decomp-repair` family `shared_deref_pointer_local` (RetroReversing/decomp-repair#2664), which emits 1 proposal on the 60-score seed that scores 0.

Failed experiments that would otherwise be repeated:
- `void *task = createEffectTask(...); *M2C_FIELD(task, s32 **, 0x24) = i;` (block-local `task` only): unchanged at 60 (the loaded `s32 *` pseudo is still single-set).
- `s32 *ptr = M2C_FIELD(...); *ptr = i;` in the loop body only (single site): unchanged at 60 (`ptr` is still single-set).
- `do { *M2C_FIELD(...) = i; } while (0);` or `do { waitFrames(6); } while (0);`: regressed 60 -> 120.
- `s32 val = i; *M2C_FIELD(...) = val;`: regressed 60 -> 676.

What is controlled evidence and what is one function:
The `sched.c` `birthing_insn_p` priority (`7f000001`) explanation is verified from the `passes.py --sched-verbose` dump on this function; the 60 -> 0 match and `shared_deref_pointer_local` reproduction are measured on one function.
