---
title: IDO 5.3 four-case jump-table switch needs an IDO 5.3 tables4 frontend, not ido-6.0-tables4
kind: finding
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: controlled
date: 2026-12-21
---

## Case and compiler flags

A 64-instruction N64 music fade-mode dispatcher (`setMusicFadeMode` in `aero-fighters-assaul`) takes `(void *arg0, f32 arg1, f32 arg2, u8 arg3)`, switches on `arg3` over four contiguous cases `0..3` via a 4-entry jump table (`andi $t6, $a3, 0xff; sltiu $at, $t6, 4; ... sw $a3, 0x2c($sp); sll $t7, $t6, 2`), and returns `1`.

## Controlled evidence across IDO toolchains

All scores measured with the exact app judge (`fast_judge.py` and `compiler_experiments`) using `-O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`:

1. **`ido-5.3` with 5-case `switch (arg3)` (plain `u8 arg3`, `return 1;`, dummy `case 4: break;`)**: **score 150** (63/64 exact instructions, **0** regalloc/stack/order differences). The **only** mismatch in the entire function is `sltiu $at, $t6, 5` vs target `sltiu $at, $t6, 4` and the 5th jump-table word. In particular, IDO 5.3 masks `u8 arg3` into `$t6` (`andi $t6, $a3, 0xff`), keeps `sw $a3, 0x2c($sp)` in the `beqz` delay slot, and emits non-coalesced `sll $t7, $t6, 2` so all downstream `$t` temporaries (`$t8..$t2`) match byte-for-byte.
2. **`ido-6.0-tables4` with 4-case `switch (arg3)` (no `case 4`)**: **score 310**. IDO 6.0's `cfe` emits the 4-entry jump table (`sltiu 4`), but IDO 6.0's backend masks `u8 arg3` in place (`sw $a3, 0x2c($sp); andi $a3, $a3, 0xff; sltiu $at, $a3, 4; ... sll $t6, $a3, 2`), shifting the prologue store order and all downstream `$t` temporaries by -1.
3. **`ido-6.0-tables4` with 4-case `switch (arg3 & 0xFF)`**: **score 70** (14 regalloc diffs). Masks into `$t6` and puts `sw $a3, 0x2c($sp)` in the `beqz` delay slot, but IDO 6.0 coalesces `sll $t6, $t6, 2` in place instead of `sll $t7, $t6, 2`, shifting all downstream `$t` temporaries by -1.
4. **`ido-6.0-tables4` with 4-case `u8 mode = arg3 & 0xFF; switch (mode)` (or `switch ((u8)(arg3 & 0xFF))`)**: **score 15** (61/64 exact instructions, exact 4-entry jump table, exact prologue/epilogue). Consuming one extra temp advances the ring so `sll` and all downstream `$t` temporaries match, leaving only 3 regalloc rows (`andi $t7, $a3, 0xff; sltiu $at, $t7, 4; sll $t7, $t7, 2` vs target `andi $t6; sltiu $t6; sll $t7, $t6, 2`).
5. **`ido-7.1` with 5-case `switch (arg3 & 0xFF)` and `return 1;`**: **score 220** (down from 420 without `return 1;`), with both `sltiu 5` and IDO 6.0/7.1 in-place `sll $t6, $t6, 2` coalescing.
6. **`ido-5.3-cxx` with 4-case `switch (arg3)`**: **score 3297** (`beq` chain, no jump table).

## Failed experiments under `ido-6.0-tables4`

None of the following prevented IDO 6.0 from coalescing `sll $r, $r, 2` on an expression temp or masking `u8 arg3` in place in `$a3`:

- `s32`/`u32`/`u16`/`s8`/`enum`/`const u8` selector types, K&R parameter declarations, `register` locals, `default: break;`, `struct` retyping of `arg0`, `case 0,1,2,3` ordering, explicit `if (arg3 < 4)` guard, or `-O3`, `-g3`, `-cckr`, `-Wb,-O1`, `-Wo,-nosched`, `-Wo,-norun`.

## Takeaway

`ido-6.0-tables4` (see `ido-four-case-switch-never-a-jump-table.md`) solves 4-case jump tables compiled by IDO 6.0/7.1 backends, but functions compiled with an IDO 5.3 backend that also use a 4-case jump table remain blocked at score 15 under `ido-6.0-tables4` (and score 150 with 63/64 exact instructions under `ido-5.3`) until an `ido-5.3-tables4` toolchain profile is added.
