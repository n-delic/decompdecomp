---
title: IDO -O2 deref compound assignment flips addu operand order vs expanded load-add-store
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: observation
date: 2026-12-14
---

### Symptom and compiler

On `aero-fighters-assaul` (`func_802F3F2C`, 104 instructions, `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`), two field updates reading a shared CSE field (`*(s32 *)(arg0 + 0x158)` held in `$v1`) differed only in the `addu` operand order:

- Target: `addu $t5, $t4, $v1` and `addu $t9, $t7, $v1`
- Candidate (`*(s32 *)(arg0 + 8) = *(s32 *)(arg0 + 8) + *(s32 *)(arg0 + 0x158);`): `addu $t5, $v1, $t4` and `addu $t9, $v1, $t7`

In addition, the inherited saved best (score 70, 14 register rows) contained an unfaithful self-mutating shift-add `(t6 + ((t6 <<= 3))) + arg3` (computing `16 * t6 + arg3` instead of `arg3 + 9 * t6`) and a dead assignment to `t6` in an earlier `if` block, which caused IDO to allocate `t6` to `$v1` instead of `$t0` / `$t2` and shifted subsequent temp registers.

### Source change and measured result

1. Replaced `(t6 + ((t6 <<= 3))) + arg3` with `arg3 + (sp28 * 9)` using a dedicated `s32 sp28` (and dropped the dead `t6` assignment and stray `__repair_phase_t6` local): **70 -> 10** (exact judge, 2 `addu` operand-order rows remaining).
2. Rewrote both expanded stores `*(s32 *)(arg0 + off) = *(s32 *)(arg0 + off) + *(s32 *)(arg0 + 0x158);` as compound assignments `*(s32 *)(arg0 + off) += *(s32 *)(arg0 + 0x158);` (swapping the `+` operands also produced 0): **10 -> 0** (exact byte-identical match verified via `compile_and_diff`).

### Permuter gap and fix

`decomp-repair`'s `deref_compound_store` family previously only accepted plain identifier/numeric or parenthesized `(...)` RHS operands, so it skipped `*(s32 *)(arg0 + 8) = *(s32 *)(arg0 + 8) + *(s32 *)(arg0 + 0x158);` and `M2C_FIELD(...)` RHS operands. Extending `deref_compound_store` (`RetroReversing/decomp-repair#3338`) to accept pointer dereferences, `M2C_FIELD`/`M2C_BITWISE`, and subscript RHS operands turns the 10-point candidate into a score-0 match in a single child.

### Scope of evidence

Single-function observation on `func_802F3F2C` with IDO 7.1 `-O2`; the `deref_compound_store` extension is general C syntax normalization tested with unit tests and verified 10 -> 0 on the exact judge.
