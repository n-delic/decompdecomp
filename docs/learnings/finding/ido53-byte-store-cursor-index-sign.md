---
title: IDO 5.3 byte-fill do-while loop needs indexed u8* parameter to keep masked u8 arg in $a1
kind: finding
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-14
---

## Symptom

A 13-instruction N64 byte-fill loop (`memset`-like leaf: `sw $a1, 4($sp); andi $t6, $a1, 0xff; move $a1, $t6; beqz $a2; move $v0, $zero; move $v1, $a0; ... sb $a1, ($v1)`) stalled at score **25** under `ido-7.1 -O2` and score **20** (4 register diffs) under `ido-5.3 -O2` across 82 attempts.

Under `ido-5.3 -O2`, the saved best (`s8 *arg0, u8 arg1, u32 arg2` with `p = arg0; do { i++; *p = temp; p++; } while (i < arg2);`) emitted:
- `move $v0, $zero` before `beqz $a2`,
- `move $v1, $a0` in the `beqz` delay slot, and
- `move $a0, $t6` after `beqz` (storing `sb $a0, ($v1)` instead of `sb $a1, ($v1)`).

## Cause and Fix

Two changes were required together under `ido-5.3 -O2`:

1. **Fold the lockstep pointer cursor into an indexed parameter store (`arg0[i] = ...; i++;` or `while (++i < arg2)`):** letting IDO strength-reduce `arg0[i]` itself keeps `move $v1, $a0` after `beqz $a2` instead of copying `arg0` before the guard.
2. **Match the pointer parameter's signedness to the stored byte (`u8 *arg0` instead of `s8 *arg0`):** storing a `u8` value into `s8 *arg0[i]` inserts a byte-signedness conversion that prevents `uopt` from keeping the masked `arg1` in `$a1` before `beqz $a2`.

Under `ido-7.1 -O2`, the same natural C folds `andi $a1, $a1, 0xff` in-place (omitting `move $a1, $t6`, score 105), confirming `ido-5.3 -O2`.

## Source change and measured result

| Variant | Compiler | Score |
| :--- | :--- | ---: |
| Saved best (`s8 *arg0`, `p = arg0; do { i++; *p = temp; p++; } while (i < arg2);`) | `ido-7.1 -O2` | 25 |
| Saved best | `ido-5.3 -O2` | 20 |
| Indexed `arg0[i] = temp; i++;` alone (still `s8 *arg0`) | `ido-5.3 -O2` | 80 |
| Indexed `arg0[i] = arg1; while (++i < arg2)` with `u8 *arg0` | `ido-7.1 -O2` | 105 |
| Indexed `arg0[i] = temp; i++;` or `arg0[i] = arg1; while (++i < arg2)` with `u8 *arg0` | `ido-5.3 -O2` | **0** |

## Failed experiments that would otherwise be repeated

- `for (i = 0; i < arg2; i++)` and `while (i < arg2)` loops under `ido-5.3 -O2`: IDO unrolls them by 4 (score 1315–1775); with `-Wo,-loopunroll,0`, IDO emits `bne $v0, $a2` instead of `sltu $at, $v0, $a2; bnez $at` (score 320–520).
- `s32 arg1; arg1 = (u8)arg1;` under `ido-5.3 -O2`: gets the target's registers, but drops `sw $a1, 4($sp)` (score 160).
- `u8 *arg0` alone while keeping the explicit cursor `p = arg0; *p = arg1; p++;`: score 60.

## Automation

Extended `param_cursor_counter_index` (in `decomp-repair`, PR #3235) to accept store dereferences (`*p = val;`) and emit a combined child that flips `s8 *` <-> `u8 *` on stored byte parameters. Verified `decomprepair run param_cursor_counter_index` reaches score **0** directly from the saved best under `ido-5.3 -O2`.
