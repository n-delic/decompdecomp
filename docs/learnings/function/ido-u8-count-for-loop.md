---
title: IDO 7.1 u8 count local with s32 callee return and strided for-loop
kind: function
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: observation
date: 2026-12-18
---

## Case

72-instruction N64 function (`func_802AEE88` in `aero-fighters-assaul`), built with
`ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`.

The saved best (score 190) already matched the stack frame (`0x80`) and all stack slots
(`sp5C`, `sp6C`, `sp74`), leaving 6 regalloc rows (`$s0`/`$s1` swapped between loop index and
byte-offset induction variable) and 2 reordered rows around the loop entry guard:

- Target: `andi $v1, $v0, 0xff; beqz $v1, end; andi $a0, $v0, 0xff; blez $v1, end; move $s1, $zero; move $s2, $a0; move $s0, $zero`
- Saved best: `andi $v1, $v0, 0xff; beqz $v1, end; move $s1, $zero; blez $v1, end; move $s0, $zero; move $s2, $v1`

## Source change and measured result

In one combined edit (`fast_judge.py` and app `compile_and_diff`, revision `ed8c51f2efdf3f1ebd7c`):
1. Retyped the masked count local `temp_v0_2` from `s32` to `u8`, while **keeping** the callee
   prototype `s32 func_80211B08(...)` (so IDO emits `andi $v1, $v0, 0xff` on the `s32` return
   value and a second `andi $a0, $v0, 0xff` in the `beqz` delay slot).
2. Retyped the array base `sp6C` from `s32` to `s32 *`.
3. Removed the m2c `var_s1 = temp_v0_2 & 0xFF; temp_a1 = var_s1;` alias and nested
   `if (temp_a1 != 0) { var_s1 = var_s0 = 0; if (temp_a1 > 0) { cnt = temp_v0_2 & 0xFF; do { ... *(s32 *)(sp6C + var_s0) ...; var_s1++; ... var_s0 += 4; } while (var_s1 != cnt); } }`
   and replaced it with `if (temp_v0_2 != 0) { for (var_s1 = 0; var_s1 < temp_v0_2; var_s1++) { ... sp6C[var_s1] ... } }`.

Measured scores (`fast_judge.py`): **190 -> 0 (byte-identical)**.

Automated as Rust-only `decomp-repair` family `masked_byte_count_for_loop`
(`RetroReversing/decomp-repair#3621`), verified via `decomprepair propose --only masked_byte_count_for_loop`
reproducing 190 -> 0 in a single step.

## Failed experiments

- Keeping `s32 temp_v0_2` and writing `if ((temp_v0_2 & 0xFF) != 0) { for (var_s1 = 0; var_s1 < (temp_v0_2 & 0xFF); var_s1++) ... }` (or `(u8)temp_v0_2` casts): **190 -> 600** (emitted `beql` + `mov.s` in delay slot and `andi $s2, $v0, 0xff` after `blez`).
- Changing the callee prototype to `u8 func_80211B08(...)` alongside `u8 temp_v0_2`: **190 -> 230** (IDO omitted the mask before `beqz $v0`, shifting temp registers `$t6`/`$t7`/`$t8`).
- Hoisting `cnt = temp_v0_2 & 0xFF` before `for (var_s1 = 0; var_s1 < cnt; var_s1++)`: **190 -> 1385** (IDO strength-reduced the bound with `sll $s1, $v1, 2` and `slt`).
- Keeping the `do-while` structure and only moving `cnt = temp_v0_2 & 0xFF` before `if (temp_a1 > 0)`: **190 -> 465**.

## Controlled vs one-function evidence

One-function observation on `func_802AEE88` under IDO 7.1 `-O2`. The controlled comparison of
`s32` local + mask (600), `u8` callee return (230), and `s32` callee return + `u8` local (0)
shows that all three pieces (`u8` count local, `s32` callee prototype, and `for` loop with
typed pointer indexing) are needed together.
