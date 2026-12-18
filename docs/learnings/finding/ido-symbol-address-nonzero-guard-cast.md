---
title: IDO 7.1 integer cast preserves beqz on symbol address and comma RHS orders cursor lui
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-18
---

## Function and compiler

`func_8022B088` in `aero-fighters-assaul` (91 instructions, `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`; identical output under `ido-5.3 -O2 -mips2`).
Three conditional 4-byte BSS/RAM zeroing loops around reloads of `gHeapResetMark`, where the second and third `else` arms guard entry with `beqz $v0` on a link-time symbol address (`&func_802000A0` and `D_80349530 + 1`).

The saved best (score **235**) wrote `if ((&func_802000A0) != NULL)` in the second `else` arm (plus a stray `& 0xFFu` mask on the loop bound and six `if (1) {}` fillers in the third arm). Under IDO `-O2`, comparing the address of an external object directly against `NULL` (`(&sym) != NULL`) is constant-folded to `1`, deleting the target's `beqz $v0, 0xfc`.

## Source change and measured results

Measured with the app's exact judge (`fast_judge.py` and `compile_and_diff` via `setup.py try`, `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`):

- Saved best (`if ((&func_802000A0) != NULL)` + `& 0xFFu` + six `if (1) {}`): **235** (missing `beqz $v0, 0xfc`, extra `andi $v0, $a0, 0xff`, 7 regalloc).
- Remove `& 0xFFu` and store `(u32)(&func_802000A0)` in a `u32 end2` local (`if (end2 != 0)`), drop the six `if (1) {}` fillers and unify the section-3 loop cursor: **15** (`beqz` recovered, exact instruction order, 3 regalloc: `end2` in `$a0` instead of `$v0`).
- Reuse `void *temp_v0 = (void *)(u32)(&func_802000A0)` and merge section-1 `temp` into `var_a1`: **10** (only 2 regalloc: `lui $a0; addiu $v0, $a0` vs `lui $v0; addiu $v0, $v0`).
- Drop the named `temp_v0` local in section 2 and write `if (0U < (u32)(&func_802000A0))`: **60** (0 regalloc — `lui $v0; addiu $v0, $v0; beqz $v0` all exact; only `lui $v1, 0x8012` is reordered by 1 instruction: before `addiu $v0` if cursor init precedes `if`, or after `beqz $v0` if inside `if`).
- Keep the unnamed integer cast and order cursor init after the symbol address via a comma expression on the RHS of `!=`:
  ```c
  if ((u32)(&func_802000A0) != ((__repair_phase_var_a1 = 0x80125800), 0U))
  ```
  **0** (byte-identical match, 91 instructions, revision `3fb954e140d47c934f49`).

Notes:
- Casting `(&sym)` to `(u32)` in `if ((u32)(&sym) != 0U)` (or `0U < (u32)(&sym)`) prevents IDO from constant-folding the null check, while keeping `&sym` as an unnamed CSE temporary so `lui $v0; addiu $v0, $v0` stays in `$v0` (whereas assigning it to a named loop-live local caused `lui $a0; addiu $v0, $a0`).
- The comma expression `!= ((cursor = 0x80125800), 0U)` is scheduling scaffolding that forces `la $v0, func_802000A0` before `li $v1, 0x80125800` before `beqz $v0` so `lui $v1` lands between `addiu $v0` and `beqz $v0` with `ori $v1` in the branch delay slot.

## Failed experiments

- Plain C `for` loops (`for (p = (u32 *)0x80125800U; (u32)p < (u32)func_802000A0; p++)`): **1785** under both `ido-7.1` and `ido-5.3` (IDO emits `sltu $at, $v0, 0x80125801; bnez $at` instead of `beqz $v0`).
- `temp_v0 = &func_802000A0;` without `(u32)` cast: **160** (IDO folds `temp_v0 != NULL` to `1`).
- `ido-5.3 -O2`, `ido-7.1 -O3`, `ido-7.1 -O2 -g3`, `ido-7.1 -O2 -mips1`: identical or worse (10 / 130 / 270 on the score-10 candidate; 60 / 180 / 490 on the score-60 candidate).

## Scope of evidence

One function (`aero-fighters-assaul` `func_8022B088`, 91 instructions) verified under the app's exact judge.
