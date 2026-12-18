---
title: IDO 7.1 unsigned guarded OR compound and 4-way byte chain split (245 -> 0)
kind: function
compiler: ido-7.1 -O2 -mips2 -G 0
evidence: observation
date: 2026-12-18
---

What the function (or case) looked like and the exact compiler and flags:

- `aero-fighters-assaul` `func_80233BA0` (82 instructions, libultra `Sprite` initializer).
- Compiler and flags: `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`.
- Saved best (score 245) had every instruction except one matching: the target emitted `ori $t5, $t3, 1` reusing `$t3` (`0x200`) for `*(s16 *)(v0 + 0x14) = k | one;`, whereas the saved best constant-folded `k | one` to `addiu $t4, $zero, 0x201`, shifting 9 downstream temporary registers by 1.

The source change, and the measured result before and after (scores, the judge used):

Measured with both isolated `fast_judge` and the running app's `compile_and_diff` (exact match revision `452c6e0b1c5b87fd6379`):

1. Retyped the halfword slot at `v0 + 0x14` from `s16` to `u16` and changed the guarded update from `*(s16 *)(v0 + 0x14) = k | one;` to `*(u16 *)(v0 + 0x14) |= 1;` (or `|= one;`): **245 -> 20**.
   - Hypothesis (IDO source unavailable): writing `= k | one` constant-folds to `addiu 0x201`; writing `|= 1` on signed `*(s16 *)` forces an `lh` reload before `ori` (score **530**); writing `|= 1` (or `|= one`) on unsigned `*(u16 *)` lets IDO reuse `$t3` (`0x200`) directly via `ori $t5, $t3, 1`, leaving only 4 register-allocation rows at the tail (`$t0`/`$t1` vs `$t1`/`$t2`).
2. Split the 4-way chained byte store `v0[0x1B] = v0[0x1A] = v0[0x19] = v0[0x18] = 0xFF;` into four separate stores in right-to-left order (`v0[0x18] = 0xFF; v0[0x19] = 0xFF; v0[0x1A] = 0xFF; v0[0x1B] = 0xFF;`): **20 -> 0** (byte-identical).
   - `chained_assignment_split` only handles 2-target chains (`parts.len() == 3`), so it emitted 0 variants for the 4-target chain.

Added two Rust-only `decomp-repair` families in `RetroReversing/decomp-repair#3641`:
- `unsigned_guarded_or_compound` (`245 -> 20`, 1 child)
- `multi_chained_assignment_split` (`20 -> 0`, child 0 right-to-left; child 1 left-to-right scored `40`)

Failed experiments that would otherwise be repeated:

- `*(s16 *)(v0 + 0x14) |= 1;` (signed `s16` instead of `u16`): **530** (forces `lh` reload).
- Removing the `one = 1;` local: **295** (needed for IDO's register reuse).
- Rewriting from scratch with `v0 = (u8 *)arg0 + 0x18` inside and after `if (arg1 != NULL)` and `*(s16 *) |= 1`: **5650** (folds offsets onto `$a0`).

What is controlled evidence and what is one function:

- Single-function observation (`func_80233BA0`), verified step-by-step on the exact judge (`245 -> 20 -> 0`) and reproduced through the two new `decomp-repair` families.
