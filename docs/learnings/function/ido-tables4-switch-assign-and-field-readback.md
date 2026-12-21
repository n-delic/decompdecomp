---
title: IDO 6.0 tables4 four-case switch assignment folding, u8 constant CSE, and stored-field branch readback
kind: function
compiler: ido-6.0-tables4 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-21
families: switch_selector_store_fold, stored_field_branch_readback
---

What the function (or case) looked like and the exact compiler and flags:

A 157-instruction N64 beam-shot initializer (`func_80289128` / `initBeamShot` in `aero-fighters-assaul`)
with a 4-entry jump table (`andi $t1, $t0, 0xff; addiu $t2, $t1, -1; sltiu $at, $t2, 4; beqz $at, ...;
sb $t0, 0x81($s0)`). The saved best under `ido-7.1` scored **397** with a spurious 7th parameter
(`f32 unused_parameter`), a stray duplicate `s0->f4C = arg4;` store, and a fake `case 5: break;` added to
force a jump table under stock IDO 7.1.

The source change, and the measured result before and after (scores, the judge used):

All scores measured with `fast_judge.py --toolchain ido-6.0-tables4` (and final exact match confirmed via
app MCP `suggest` -> `MATCH`, score **0**):

1. Switch compiler profile from `ido-7.1` to `ido-6.0-tables4`, drop the spurious `f32 unused_parameter`
   (matching the 6-arg caller `func_802AA2EC`), remove the stray duplicate `s0->f4C = arg4;` and fake
   `case 5: break;`: **665** (4-entry jump table matches the ROM table size, fixing all stack spill
   offsets `0x2f`/`0x30`/`0x34`).
2. Fold `s0->f81 = arg3;` into `switch (s0->f81 = arg3)` (`switch_selector_store_fold`): **665 -> 305**
   (eliminates the duplicate `lbu`, emits `andi $t1, $t0, 0xff`, and schedules `sb $t0, 0x81($s0)` in the
   `beqz` delay slot).
3. Change `s8 fCD;` to `u8 fCD;` (same unsigned byte type as `u8 fCC;`, allowing IDO uopt to CSE `1` into
   one `addiu $v0, $zero, 1` across `s0->fCC = 1; s0->fCD = 1;`) and order `s0->fC8 = arg2;` before
   `s0->f4C = arg4;`: **305 -> 90** (zero instruction/order diffs, only a +1 round-robin temp register
   rotation `$t9..$t5` -> `$t0..$t6` from `lbu $t0, 0x2f($sp)` onward).
4. Replace `if (arg4 == 2 || arg4 == 4)` with `if (s0->f4C == 2 || s0->f4C == 4)` immediately after
   `s0->f4C = arg4;` (`stored_field_branch_readback`): **90 -> 0** (exact match). Reading back `s0->f4C`
   keeps the exact same instructions while consuming one uopt temp and rotating `$t9..$t5` into
   `$t0..$t6`.

Failed experiments that would otherwise be repeated:

- Removing `v0` (`s0->f04 = uvDobjAllocId();`), using `arg0` directly without `Obj *s0`, switching on
  `s0->f81` after `s0->f81 = arg3;`, and adding an `s32 pad;` local all compiled identically (score **90**).
- Rewriting `if (arg4 == 2 || arg4 == 4)` as a ternary argument to `uvDobjSetModel` regressed (**1020**).
- Swapping `s0->fC8 = arg2;` ahead of `s0->f60 = arg5;` regressed (**330**).

What is controlled evidence and what is one function:

Verified on one function (`initBeamShot`) with the exact judge (`ido-6.0-tables4`), and both new
Rust-only repair families (`switch_selector_store_fold`: **665 -> 305**, `stored_field_branch_readback`:
**90 -> 0**) were verified by running `decomprepair run` and judging their proposed children directly.
