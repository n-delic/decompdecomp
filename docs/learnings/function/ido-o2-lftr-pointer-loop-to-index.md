---
title: IDO -O2 LFTR pointer loop un-strength-reduction to integer index loop
kind: function
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: observation
date: 2026-12-21
---

## Function and compiler
- `aero-fighters-assaul` `func_802CA4E8` (94 instructions), compiled with `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`.
- Saved best (score 367) had an extra unused `f32` parameter and an m2c/hand-lowered pointer loop (`var_s0 = &D_80327130; tgt = &D_80327170; lim = &D_80327168; end = &D_80327130 + var_s3; end2 = &D_80327130 + (var_s3 << 2); var_s2 = 0; do { ... var_s0 += 1; var_s1 -= 9; var_s2 += 4; } while (var_s0 != tgt);`).
- Target saves 10 registers (`$ra`, `$fp`, `$s7..$s0`) in a `0x40` frame and computes TWO separate `sll`+`addu` bounds (`$fp = ($s3 << 2) + $s0` and `$s7 = ($s3 << 2) + $s0`) in the loop preheader. Writing both pointer bounds directly in C lets IDO CSE them into one register, shrinking the frame to `0x38` (9 saved regs) and stalling six prior sessions at 367.

## Source change and measured result (exact judge)
1. Dropped the unused `f32` parameter (`void func_802CA4E8(Arg0 *arg0)`), replaced the pointer loop with its original integer index loop `i = 0; do { ... D_80327130[i] ... i == sel ... i < 14 ... arg0->unk38[i] ... y -= 9; i++; } while (i < 16);` (`0x80327170 - 0x80327130 = 0x40 = 16 * 4`, `0x80327168 - 0x80327130 = 0x38 = 14 * 4`), and widened `u8 sel` to `s32 sel`:
   - With `u8 sel`: score `384` (IDO still reused `$s4` for `lim`, frame `0x38`).
   - With `s32 sel` (`do { ... y -= 9; i++; } while (i < 16);`): score **`30`** (exact `0x40` frame, both LFTR `sll`+`addu` bounds in `$fp`/`$s7`; only 6 regalloc diffs: `$t8`/`$t9` and `$fp`/`$s7` swapped).
2. Existing `decomp-repair` family `loop_invariant_key_copy` (`s32 key = sel;` used in both `i == key` comparisons): **`30 -> 0`** (byte-identical match, rev `c870315d25820ced8467`).
3. Added Rust-only `decomp-repair` family `lftr_pointer_loop_to_index` (`RetroReversing/decomp-repair#3748`):
   - On saved best (367, with unused `f32` param): `367 -> 235 -> 205`.
   - After dropping the unused `f32` param (394): `394 -> 35 -> 5` in one step.

## Failed experiments
- Keeping pointer arithmetic and trying different expressions for `end`/`end2` (`&D + sel`, `(s32)&D + (sel << 2)`): IDO CSEs them into one register (`0x38` frame, score 367–409).
- Writing `y = 0xA3 - i * 9` inline instead of `y = 0xA3; ... y -= 9;`: score `959–969`.
- `for (i = 0; i < 16; i++) { ... y -= 9; }`: swaps `addiu $s1, $s1, -9` and `addiu $s2, $s2, 4` at the loop latch (`50` vs `30`).
- Prototyping `void update_rgba(u8, u8, u8, u8)` with `u8 c` or `s32 c`: emits three separate `andi ..., 0xff` instructions (`450–550`) instead of `andi $a0, $v0, 0xff; move $a1, $a0; move $a2, $a0`.

## Scope
- Single-function observation on `aero-fighters-assaul` `func_802CA4E8`. Hypothesis: IDO `-O2` uopt's LFTR runs after CSE, so two identical `i == sel` comparisons inside an integer-indexed loop naturally emit two separate `sll`+`addu` preheader bounds (`$fp`, `$s7`), whereas writing pointer-offset bounds directly in C allows CSE to collapse them.
