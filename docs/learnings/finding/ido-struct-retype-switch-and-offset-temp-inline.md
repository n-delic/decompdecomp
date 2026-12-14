---
title: IDO 7.1 struct retype unblocks switch-temp and offset-pointer inline for frame size and $t0
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-14
---

What the function (or case) looked like and the exact compiler and flags:

`func_802C49A0` (492 instructions, N64) compiled with `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`.
The m2c saved best (score 21) matched all 492 instructions except 6 stack-offset rows (frame `0x40` vs target `0x38`, with `sp34` already at `0x34($sp)` and `temp_a0` spill at `0x30($sp)`) and 3 regalloc rows (`lw $v0, 4($s0)` / `sltiu $at, $v0, 0x34` / `sll $t0, $v0, 2` vs target `$t0`).
The function accessed `u8 *arg0` via `M2C_FIELD`, stored `temp_a0 = arg0 + 0x48` for `copy_matrix`/`func_802CF148`, and read `temp_t0 = M2C_FIELD(arg0, u32 *, 4)` before a run of `s32`/`s8`/`f32` zero stores and `switch (temp_t0)`.

The source change, and the measured result before and after (scores, the judge used):

Measured with `fast_judge.py` and confirmed byte-identical in the running app (`compile_and_diff`, revision `1800caa73240c3dcacf6`):

1. **Retype `arg0` as a struct + drop `temp_t0` (`switch (arg0->unk4)`):** **21 -> 9**. Eliminated all 3 regalloc diffs (`$v0` -> `$t0`, since an expression switch subject uses `$t0` rather than a register-promoted local in `$v0`) and freed `temp_t0`'s frame slot.
2. **Also inline `temp_a0 = arg0 + 0x48` into `M2C_FIELD(arg0 + 0x48, s32 *, -0x44) = arg1` and both call sites:** **9 -> 0** (frame `0x40` -> `0x38`, byte-identical).

Hypothesis (unconfirmed in proprietary IDO source): `M2C_FIELD(arg0, s8 *, ...)` (`char *`) stores alias `M2C_FIELD(arg0, u32 *, 4)`, blocking IDO from hoisting `lw $t0, 4($s0)` above the byte stores unless `arg0` is accessed through a typed struct whose distinct fields IDO disambiguates. Once `arg0` is retyped as a struct, inlining `temp_t0` and `temp_a0` removes both 4-byte IDO local home slots and brings the frame from `0x40` down to `0x38`.

Failed experiments that would otherwise be repeated:

- Dropping `temp_t0` directly on `M2C_FIELD` without struct retyping: **21 -> 607** (aliasing prevents hoisting the switch load past the `s8` zero stores).
- `struct_retype_raw_offsets` alone (keeping `temp_t0` and `temp_a0`): **21 -> 21** (unchanged).
- Inlining `temp_a0` alone (keeping `temp_t0`): **21 -> 24**.
- `register u32 temp_t0`, `register void *temp_a0`, `void` return types on externs: all **21**.
- Reordering `sp34` / `temp_a0` declarations or changing `sp34` type (`f32`, `s16`, `s8`) while keeping `temp_a0`: all **9**.
- Replacing `M2C_FIELD(arg0->unk48, s32 *, -0x44) = arg1` with `arg0->unk4 = arg1`: **9 -> 400**.

What is controlled evidence and what is one function:

Verified on one 492-instruction function (`func_802C49A0`) with controlled ablations of each step. Automated by the Rust-only `decomp-repair` family `struct_retype_temp_inline`, which closes `func_802C49A0` directly from score 21 to 0 (child 0 = 0, child 1 = 9, child 2 = 24).
