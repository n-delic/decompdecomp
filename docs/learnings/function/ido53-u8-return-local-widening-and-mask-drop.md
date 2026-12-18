---
title: IDO 5.3 u8 return local widening to s32 and redundant parameter mask drop
kind: function
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-18
---

## Symptom

A 12-instruction N64 leaf table-lookup function returning `u8` stalled at score **200** under the project's default `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712` profile across many attempts.

The target assembly masks a `u8` parameter into `$t6`, homes `$a0` to `0($sp)`, range-checks `1 <= t6 <= 6`, loads an element with `lbu $v0, %lo(table)($v1)` on the hit path, and on the default path emits:

```asm
addiu $v1, $zero, 0x63
jr    $ra
andi  $v0, $v1, 0xFF
```

The saved best at score 200 (with m2c scaffolding: `if (1) {}`, `do { temp_t6 = (unsigned long long)(arg0 & 0xFF); ... } while (0);`, `u8 ret;`, `goto done;`) matched 11 of 12 instructions under `ido-7.1 -O2`, differing only in the final delay slot: `move $v0, $v1` instead of `andi $v0, $v1, 0xFF`.

## Cause and joint trap

Two independent changes were needed together with switching the per-function profile from `ido-7.1 -O2` to `ido-5.3 -O2`:

1. **Widening the return local (`u8 ret` -> `s32 ret`)**: In `ido-5.3 -O2`, assigning a constant into an `s32` local (`ret = 0x63;`) and returning it from a `u8` function emits `addiu $v1, $zero, 0x63; jr $ra; andi $v0, $v1, 0xFF`, while leaving the `lbu` path unmasked (`lbu $v0, %lo(table)($v1)`). Under `ido-7.1 -O2`, widening `ret` to `s32` regresses the saved best (`200 -> 300`).
2. **Dropping the redundant `(arg0 & 0xFF)` mask on `u8 arg0`**: As documented in `docs/learnings/finding/ido53-u8-redundant-mask-joint-trap.md`, keeping an explicit `(arg0 & 0xFF)` copy on a `u8` parameter under `ido-5.3 -O2` shifts the index register from `$t6` to `$t7` (score `20`). Writing plain `if (arg0 >= 1 && arg0 <= 6)` puts the implicit `u8` mask in `$t6`.

## Source change and measured result

| Source | `ido-7.1 -O2` | `ido-5.3 -O2` | Notes |
| :-- | --: | --: | :-- |
| Saved best (`u8 ret`, `(arg0 & 0xFF)` + scaffolding) | 200 | — | 1 opcode diff (`move` vs `andi 0xff`) under 7.1 |
| Saved best with `s32 ret` (widened return local) | 300 | 20 | 4 regalloc diffs (`$t7` vs `$t6`) under 5.3 |
| Clean `if/else` (`u8 ret`, no `(arg0 & 0xFF)`) | 280 | 200 | 1 opcode diff (`move` vs `andi 0xff`) under 5.3 |
| Clean `if/else` (`s32 ret`, no `(arg0 & 0xFF)`) | — | **0** | Byte-identical match, zero scaffolding |

Clean matching shape:

```c
extern u8 table[];

u8 lookup(u8 arg0) {
    s32 ret;

    if (arg0 >= 1 && arg0 <= 6) {
        ret = table[arg0];
    } else {
        ret = 0x63;
    }
    return ret;
}
```

## Permuter coverage

`decomprepair` already proposes `s32 ret;` / `int ret;` on both the saved best and the clean `u8 ret` form via `narrow_widening` and `width_promotion`. No new `decomp-repair` family is needed; the blocker was that both widening `ret` and dropping `(arg0 & 0xFF)` regress under `ido-7.1 -O2` and only pay off under `ido-5.3 -O2`.

## Failed experiments that would otherwise be repeated

Under `ido-7.1 -O2`:
- Widening `ret` to `s32`, `u32`, `s16`, `u16`, or `s8` on the saved best: all scored **300** (worse than 200).
- Returning directly on the `if` branch and using `s32 ret = 0x63; return ret;` on the default branch: **220** under `ido-7.1 -O2`, **235** under `ido-5.3 -O2`.
- Writing a `switch (arg0)` returning the table constants: **2585** (`ido-7.1`) / **2710** (`ido-5.3`).
- Initializing `u8 ret = 0x63;` or `s32 ret = 0x63;` before the `if`: **755 / 360** (`ido-7.1`) and **740 / 345** (`ido-5.3`).

## Evidence scope

- Controlled `ido-7.1 -O2` vs `ido-5.3 -O2` comparison via `fast_judge.py` on one 12-instruction N64 leaf lookup function, confirmed matched at score **0** in the app via `suggest`.
