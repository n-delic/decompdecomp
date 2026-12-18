---
title: IDO 5.3 -O2 binary call operand staged into dead local fixes addu operand order
kind: function
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: observation
date: 2026-12-18
---

## What the function looked like

- Project / function: `aero-fighters-assaul` `func_8028C9D0` (99 instructions, N64 MIPS).
- Function default profile was `ido-7.1` (saved best score `170` with `volatile`, `do {} while (0)`, `__repair_home0`, and `& 0xFFFFFFFFFFFFFFFFu` scaffolding), while the autopilot profile probe recorded score `5` under `ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul` (which matches 119+ other functions in the project).
- Under `ido-5.3 -O2`, the sole remaining mismatch (score `5`, 1 regalloc row) was:
  - Target: `addu $t3, $t2, $v0`
  - Compiled: `addu $t3, $v0, $t2`
  from `sum = sp3C + func_8021E83C(arg2);`.

## Source change and measured result

Extracting the inline call operand into a dead/unused scalar local declared in the function (`sp38`, `sp34`, or `sp30`) before the addition:

```c
sp3C = func_8021E83C(arg1);
sp38 = func_8021E83C(arg2);
sum = sp3C + sp38;
sp30 = (0x140 - sum) / 2;
```

- Exact judge (`fast_judge.py` and app `suggest` under `ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul`): `5 -> 0` (app saved score `170 -> 0`).
- Automated by Rust-only `decomp-repair` family `binary_call_operand_local` (RetroReversing/decomp-repair#3613), whose 3 generated children from the score-5 seed all score `0`.

## Failed experiments

Under `ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul`:
- Swapping operands in C (`sum = func_8021E83C(arg2) + sp3C;`): still `5` (IDO emits `addu $t3, $v0, $t2` either way).
- Casting either operand to `u32` (`(u32)sp3C + func_8021E83C(arg2)` or `sp3C + (u32)func_8021E83C(arg2)`): still `5`.
- `sum = func_8021E83C(arg2); sum += sp3C;`: still `5`.
- `sum = sp3C; sum += func_8021E83C(arg2);`: `494`.
- Inlining `sum` into the division (`(0x140 - (sp3C + sp38)) / 2`, `(0x140 - sp3C - func_8021E83C(arg2)) / 2`): `460`–`575`.
- Compiling the exact matching C under `ido-7.1` default (`335`) or `ido-7.1 -O1` (`581`) or `ido-5.3 -O1` (`581`).

## Scope of evidence

One function (`func_8028C9D0`, N64 `ido-5.3 -O2`) verified with the exact judge (`fast_judge.py` and app `suggest`).
