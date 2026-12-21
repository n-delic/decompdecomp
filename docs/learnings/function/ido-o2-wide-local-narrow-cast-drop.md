---
title: IDO -O2 redundant (u8) casts on an s32 local loaded from a u8 global spill an extra saved register
kind: function
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: observation
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

A 220-instruction main-loop update function (`func_802AF8D8` in an N64 flight-combat game, IDO 7.1 `-O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`). The saved best (m2c draft with search scaffolding, score 531) loaded `extern u8 sGameMode;` into `s32 temp_s3;` and read it everywhere through redundant `((u8) temp_s3)` casts. Target frame is `0x50` with `$s0..$s3` and `$ra` saved; the saved best had frame `0x90`, saved an extra `$s4`, loaded `sGameMode` into `$s4`, and emitted two extra `andi $s3, $s4, 0xff` instructions.

The source change, and the measured result before and after (scores, the judge used):

1. Dropping the redundant `((u8) temp_s3)` casts while keeping `s32 temp_s3;` eliminated both `andi $s3, $s4, 0xff` instructions and the `$s4` spill in one edit, leaving only 8 stack-offset differences (`531 -> 8`, `fast_judge.py` under `ido-7.1 -O2`).
2. Stripping search scaffolding (`arg0_in_2`, `arg0`, `once_0`/`join_0`), unused/duplicate locals (`temp_v0_2`, `temp_v1_2`), and inlining single-use pointer temporaries (`sp28`, `sp2C`, `temp_s1`, `var_a0`, `var_s2`) shrunk the frame from `0x80` to `0x58` (`8 -> 2`, only `addiu $sp, $sp, ±0x58` vs `±0x50`).
3. Inlining `temp_v1` and `temp_fv0` (`M2C_FIELD(arg0, f32 *, 0x32B0) = getFrameTime(); M2C_FIELD(arg0, f32 *, 0x32A8) += M2C_FIELD(arg0, f32 *, 0x32B0);`) brought the frame to `0x50` and matched byte-identically (`2 -> 0`, verified in app judge).

Failed experiments that would otherwise be repeated:

- Retyping `s32 temp_s3;` to `u8 temp_s3;` (what `cast_reads_narrow` does), with or without dropping the `(u8)` casts: scored `586` (worse than `531`). Under IDO 7.1 `-O2`, a `u8` local still kept `$s4` and emitted two `move $s3, $s4` instructions.
- Rewriting control flow into clean `if`/`else` with `continue` before addressing `((u8) temp_s3)`: scored `2271` because IDO reordered the `$s1`/`$s2` address setups and branch shapes.

What is controlled evidence and what is one function:

One function. Hypothesis (IDO has no source): casting an `s32` local to `u8` creates a separate CSE/uopt value whose live range conflicts with the unmasked local, forcing an extra saved register (`$s4`) and mask (`andi`), whereas keeping `s32` without the redundant casts lets uopt keep the `lbu`-loaded value in `$s3` directly. Rust-only `decomp-repair` family `wide_local_narrow_cast_drop` automates Step 1 (`531 -> 8`).
