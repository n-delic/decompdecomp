---
title: IDO 5.3 vs 7.1 non-in-place argument shift (`sll $tN, $a0, k`) and redundant `(a < b) != 0` joint trap
kind: finding
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-14
---

## Symptom

A 289-instruction N64 UI/score-rendering function in a project defaulting to `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712` stalled at score 45 (9 register-only diffs) across 93 attempts and 2,900+ Deep Permuter trials.

The target reloads a spilled local into `$a0` and passes `(x * 8) + 0xC8` as argument 0 to a call, shifting into a fresh round-robin temp register (`$t4` at the first call, `$t0` at the second) instead of shifting `$a0` in place:

```asm
lw         $a0, 0x44($sp)
addiu      $a1, $zero, 0x59
addiu      $a2, $sp, 0x48
sll        $t4, $a0, 3
jal        callee
addiu      $a0, $t4, 0xC8
```

Under `ido-7.1 -O2`, the same C expression `callee((x * 8) + 0xC8, 0x59, &buf)` shifts `$a0` in place (`sll $a0, $a0, 3; jal callee; addiu $a0, $a0, 0xC8`), which does not advance the round-robin temp counter.

At the same time, the saved best kept a redundant m2c `!= 0` wrapper around a relational comparison between the two calls:

```c
if ((temp_v0_2 < temp_v0) != 0)
```

Under IDO (both 5.3 and 7.1), `if ((a < b) != 0)` materializes the comparison into a round-robin temp register (`slt $tN, $v0, $a2; beqz $tN`), whereas `if (a < b)` emits the pseudo-branch (`slt $at, $v0, $a2; beqz $at`) without consuming a temp register.

This creates a two-axis local-minimum trap:
- Under `ido-7.1`, keeping `!= 0` scores **45** (9 regalloc rows: the extra `$t6` burned by `!= 0` accidentally realigns the round-robin counter after `ido-7.1`'s in-place `sll $a0, $a0, 3`). Dropping `!= 0` regresses to **65** (13 regalloc rows).
- Under `ido-5.3`, keeping `!= 0` fixes both `sll $t4, $a0, 3` and the following `lw $t5; addiu $t6; sw $t6`, but `!= 0` burns `$t7` instead of `$at` and shifts the rest of the block up by 1, scoring **50** (worse than `ido-7.1`'s 45), so compiler probing on the saved best rejects `ido-5.3`.
- Combining both changes — switching to `ido-5.3 -O2` **and** dropping `!= 0` (`if (temp_v0_2 < temp_v0)`) — scores **0** (byte-identical).

## Source change and measured result

| Source | `ido-7.1 -O2 ...` | `ido-5.3 -O2 ...` |
| :-- | --: | --: |
| Saved best (`if ((temp_v0_2 < temp_v0) != 0)`) | 45 | 50 |
| Drop redundant `!= 0` (`if (temp_v0_2 < temp_v0)`) | 65 | **0** |

- Confirmed with `fast_judge.py` and verified matched at score 0 in the app via `compiler_experiments` + `suggest`.
- The Rust-only `decomp-repair` family `redundant_compare_zero_drop` automates stripping `(lhs <op> rhs) != 0` to `lhs <op> rhs`.

## Failed experiments that would otherwise be repeated

Under `ido-7.1 -O2`, none of the following moved `sll $a0, $a0, 3` into `$t4`:
- Commuting `(x * 8) + 0xC8` to `0xC8 + (x * 8)`, `(8 * x) + 0xC8`, `(x << 3) + 0xC8`, or `((u32)x * 8) + 0xC8` (all 45).
- Staging `s32 sh = x * 8;` in a new local (57; grows frame `0x58` -> `0x60`, still `sll $a0, $a0, 3`) or reusing an existing local `temp_v0 = x * 8;` (45).
- Splitting the spilled local or qualifying it `volatile` (57 / 60 / 435, still `sll $a0, $a0, 3`).
- Adding explicit prototypes for all callees (45), or probing `ido-7.1 -O2 -g3` (50) and `ido-7.1 -O3` (45).

## Evidence scope

- Controlled 2-toolchain x 2-source comparison on one 289-instruction N64 function (`fast_judge.py` and app `compiler_experiments`).
- Takeaway: when an `ido-7.1` near-match shifts a reloaded argument in place (`sll $a0, $a0, k; jal; addiu $a0, $a0, C`) while the target shifts it into a fresh round-robin temp (`sll $tN, $a0, k; jal; addiu $a0, $tN, C`), treat that as a strong `ido-5.3` fingerprint, and strip any redundant `((a < b) != 0)` wrapper (`redundant_compare_zero_drop`) before comparing profiles.
