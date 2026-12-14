---
title: IDO 5.3 u16 loop element pointer local fixes base-offset addu order and float param regalloc
kind: finding
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-14
---

## Function and compiler

`aero-fighters-assaul` `func_8020802C` (36 instructions, leaf function): iterates `i = 0..4` (`u16`) over an array of 12-byte 3-float structs (`Vec3 *arg0`), computing `p->x * arg1 + p->y * arg2 + p->z * arg3 + arg4 < 0.0f` and returning `0` on the first negative result or `1` after the loop.

The project default is `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`, under which the saved best stalled at score 40 (`mtc1 $a1,$f12` / `mtc1 $a2,$f14` swapped, `$a2` used for `0xC` instead of `$a1`, and `$a1` used for the masked loop increment instead of `$t7`). The function was actually compiled with `ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`.

## Source change and measured results (`fast_judge.py` + app `suggest`)

- Saved `best.c` (`for (var_v0 = 0; ; )` with `s32 temp_t7 = (var_v0 + 1) & 0xFFFF;` and `(__repair_record_temp_v1 *)(var_v0 * 0xC + arg0)`):
  - `ido-7.1 -O2`: **40** (8 regalloc diffs)
  - `ido-5.3 -O2`: **150**
- Clean `u16 i; f32 temp; for (i = 0; i < 5; i++) { temp = arg0[i].x * arg1 + arg0[i].y * arg2 + arg0[i].z * arg3; if ((temp + arg4) < 0.0f) return 0; }` (`Vec3 *arg0`):
  - `ido-7.1 -O2`: **250**
  - `ido-5.3 -O2`: **40** (all integer loop registers matched: `addiu $a1, $zero, 0xc`, `multu $v0, $a1`, `addiu $v0, $v0, 1`, `andi $t7, $v0, 0xffff`, `slti $at, $t7, 5`, `mflo $t6`, `move $v0, $t7`; remaining 8 diffs were `addu $v1, $a0, $t6` vs `$t6, $a0`, float param `mtc1` register assignment `$f14/$f20/$f12` vs `$f12/$f20/$f14`, and `add.s` operand order).
- Adding a struct pointer local `Vec3 *p;` and staging `p = &arg0[i];` at the top of the loop body (`temp = p->x * arg1 + p->y * arg2 + p->z * arg3;`):
  - `ido-5.3 -O2`: **0** (exact byte-for-byte match, confirmed via `suggest` in the app)
  - `ido-7.1 -O2`: **210**

## Failed experiments that would otherwise be repeated

- Under `ido-5.3 -O2`:
  - Inlining `temp` into the `if` condition (`if ((arg0[i].x * arg1 + ... + arg4) < 0.0f)`): **365** (with `p = &arg0[i]`: **335**). Keeping `f32 temp` separate is required so the final `add.s` uses `$fv0` (`$f0`) + `$fv1` (`$f2`).
  - `do { ... i++; } while (i < 5);` without `f32 temp`: **425**.
  - Commuting products (`arg1 * arg0[i].x + ...`): **40** (no change).
  - Splitting `temp` into compound `+=` statements (`temp = ...; temp += ...;`): **360** / **345**.
  - `i[arg0].x` subscript swap: **40** (no change).
- Under `ido-7.1-ncc -O2`: `best.c` scored **40**, clean `u16` loop scored **215**.

## Automation and scope

- Controlled single-function measurement on `aero-fighters-assaul` `func_8020802C`.
- Automated in `decomp-repair` as Rust-only module `masked_for_element_pointer` (families `masked_for_element_pointer` and `loop_indexed_element_pointer`, PR #3285):
  - `masked_for_element_pointer` rewrites `best.c` -> score **0** under `ido-5.3 -O2` (`150 -> 0`).
  - `loop_indexed_element_pointer` rewrites the indexed `c2.c` -> score **0** under `ido-5.3 -O2` (`40 -> 0`).
