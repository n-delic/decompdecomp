---
title: Staging a global switch selector into an s32 local fixes IDO $v0/$t6 register allocation
kind: function
compiler: ido-6.0-tables4 -O2 -mips2 -G 0 -32 -non_shared -Xcpluscomm -woff 649,838,712
evidence: verified
date: 2026-12-21
---

A 33-instruction N64 dispatcher (`releaseEnemyModel`, `aero-fighters-assaul`) switches on a `u8` global (`sGameMode`)
with four contiguous cases (`0x10..0x13`), each calling one function with `*(s32 *)((u8 *)arg0 + 0x1B0)`. Under the
project default `ido-7.1 -O2`, the saved best scored 160 by pre-subtracting `s32 idx = sGameMode - 0x10;` and adding a
dummy 5th `case 4: break;` to satisfy stock IDO's 5-case jump-table threshold (`sltiu $at, $v0, 5` instead of
`sltiu $at, $t6, 4`).

Under `ido-6.0-tables4` with the flags above (`compiler_experiments`, verified via `suggest`):

- Dropping the dummy `case 4: break;` while keeping `s32 idx = sGameMode - 0x10; switch (idx)` scored 15 (3 regalloc
  rows): IDO loaded `sGameMode` into `$v0` and overwrote `$v0` in place (`addiu $v0, $v0, -0x10; sltiu $at, $v0, 4;
  sll $t6, $v0, 2`) instead of the target's `addiu $t6, $v0, -0x10; sltiu $at, $t6, 4; sll $t6, $t6, 2`.
- Switching directly on the global (`switch (sGameMode)` with `case 0x10..0x13`) scored 40 (8 regalloc rows): IDO
  loaded `sGameMode` into `$t6` and subtracted into `$t7` (`lbu $t6; addiu $t7, $t6, -0x10; ... jr $t7`).
- Staging the global into an `s32` local (`s32 mode = sGameMode; switch (mode)` with `case 0x10..0x13`) scored 0
  (exact match, no scaffolding): IDO assigns `$v0` to `mode` and `$t6` to the switch range subtraction.

This is a single-function verified result under `ido-6.0-tables4` (paired with the controlled 4-case table finding in
`docs/learnings/finding/ido-four-case-switch-never-a-jump-table.md`). Automated in `decomp-repair` by the Rust-only
`switch_selector_local_stage` module (`switch_selector_local_stage` and `switch_selector_unshift` families).
