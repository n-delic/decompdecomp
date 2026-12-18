---
title: ido comma bool goto fold
kind: function
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: observation
date: 2026-12-18
---

## Case

`func_802CC65C` in `aero-fighters-assaul` (151 instructions, N64). The function's profile was `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul` (saved best score 195), with an `ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul` trial at score 190. Cases 0–4 of the switch matched identically; only `case 5` differed.

In `case 5`, the target:
1. Hoists `lui $a0, %hi(D_803276E0)` above the `beqz $v1` branch of the `if` condition.
2. Places `move $v0, $v1` in the delay slot of the second branch (`bnez $t6, 0x22c`, the `0x400` bit test) rather than the first (`beqz $v1`).
3. Materializes `(D_80348BA2 & 0x40) != 0` into `$t8` (`sltu $t8, $zero, $v1`) above `bnez $t7`, branches `beqz $t8, 0x1fc; move $v1, $t8`, and evaluates `!((D_80348BA2 & 0x200) != 0)` via `sltu $t9, $zero, $v1; sltiu $v1, $t9, 1; bnez $v1, 0x22c`.

The saved best kept m2c's comma-assigned temporary + `goto` else-label ladder:
```c
if (((D_80348BA2 != 0) && (!(((unsigned long) D_80348BA2) & 0x400))) && ((temp_t8_2 = (D_80348BA2 & 0x40) != 0, D_8032AA90 == 0))) {
    var_v1 = temp_t8_2;
    if (temp_t8_2 != 0) {
        sp18 = (D_80348BA2 & 0x200) != 0; var_v1 = sp18 == 0;
    }
    if (var_v1 == 0) {
        ...
    } else {
        goto block_27;
    }
} else {
block_27:
    func_80231A24(D_803276E0);
}
```
Under `ido-7.1`, `sltu` reused `$v1` instead of allocating `$t8`/`$t9` (leaving `nop` in `beqz`'s delay slot), and `var_v1` landed in `$a0`, blocking the hoist of `lui $a0, %hi(D_803276E0)`.

## Source change and measured results

Measured with the app's exact judge (`fast_judge.py` and MCP `suggest`):

1. Folding the comma/temp/`goto` ladder into a single compound `if / else` with `((((D_80348BA2 & 0x40) != 0) && !((D_80348BA2 & 0x200) != 0)) == 0)` and switching the per-function profile to `ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul`:
   - `ido-7.1`: 195 -> 290 (hoisted `lui $a0`, but `ido-7.1` still reused `$v1` for `sltu`)
   - `ido-5.3`: 190 -> 60 (exact `lui $a0` hoist, exact `$t8`/`$t9` `sltu` allocation, exact `move $v1, $t8` delay slot, exact `$t0` for the final `addiu $t0, $zero, 1`)
2. Moving the widening cast from `!(((unsigned long) D_80348BA2) & 0x400)` to the leading zero-check `(((u32)D_80348BA2) != 0) && !(D_80348BA2 & 0x400)`:
   - `ido-5.3`: 60 -> **0** (exact match; moves `move $v0, $v1` from `beqz $v1`'s delay slot to `bnez $t6`'s delay slot).

Automated in `decomp-repair` as the Rust-only family `ido_comma_bool_goto_fold` (PR `RetroReversing/decomp-repair#3622`), which reproduces `190 -> 60 -> 0` from the starting `best.c` in one proposal pass.

## Failed experiments

- Writing `!((D_80348BA2 & 0x40) && !(D_80348BA2 & 0x200))` (without `== 0`) scored 740 under both `ido-7.1` and `ido-5.3` because IDO applies De Morgan's law and drops the materialized `sltu`/`sltiu` sequence.
- Writing `(((D_80348BA2 & 0x40) && !(D_80348BA2 & 0x200)) == 0)` without explicit `!= 0` inside the inner `!` scored 450 (`ido-7.1`) / 330 (`ido-5.3`), missing `sltu $t9, $zero, $v1`.
- Writing `(((D_80348BA2 & 0x200) != 0) == 0)` instead of `!((D_80348BA2 & 0x200) != 0)` cost one extra temp register rotation (`$t1` instead of `$t0` at `addiu $t0, $zero, 1`, score 70 vs 60 under `ido-5.3`).
- Keeping `ido-7.1` on the folded condition stalled at 290 because `ido-7.1` reuses `$v1` for `sltu` instead of allocating `$t8`/`$t9`.

## Scope

One function (`func_802CC65C`), with controlled `fast_judge.py` before/after measurements on both `ido-7.1` and `ido-5.3` and verified end-to-end through `decomprepair propose --only ido_comma_bool_goto_fold`. The explanation of IDO 5.3 vs 7.1 `sltu` temp allocation is a hypothesis from compiler output (IDO has no source).
