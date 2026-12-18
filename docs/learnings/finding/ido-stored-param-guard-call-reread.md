---
title: IDO 7.1 stored-parameter field read-back in guard and call avoids beql fold
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-18
families: [stored_param_guard_call_reread]
---

## Symptom
In `aero-fighters-assaul/func_802D0C40` (38 instructions, `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`), after dropping the stray 3rd argument from `func_802D4034(temp, func_80318350(arg1))` (305 -> 460), the entire function matched except the `arg1 != 0` guard and `func_80318350` call:
- Target: `beqz $a1, .L802D0CC4; move $a0, $a1; jal func_80318350; nop`
- Candidate: `beql $a1, $zero, .L802D0CC8; lw $ra, 0x1C($sp); jal func_80318350; move $a0, $a1`

## Fix and measured result
Replace both uses of `arg1` (in the `&& (arg1 != 0)` guard and in the `func_80318350(arg1)` argument) with read-backs of the field `arg1` was just stored into (`M2C_FIELD(arg0, s32 *, 0x19C)`):
```c
M2C_FIELD(arg0, s32 *, 0x19C) = arg1;
M2C_FIELD(arg0, s32 *, 0x1A0) = 1;
M2C_FIELD(arg0, s32 *, 0x1A4) = 0;
if ((M2C_FIELD(arg0, s16 *, 0x1A8) == 2) && (M2C_FIELD(arg0, s32 *, 0x19C) != 0)) {
    s32 sp20;
    temp = arg0 + 0x80;
    func_802D4034(temp, func_80318350(M2C_FIELD(arg0, s32 *, 0x19C)));
    ...
```
- Saved best (with stray 3rd arg spilling `$a1`): 305
- 2-arg form using `arg1` in guard and call: 460
- 2-arg form reading `M2C_FIELD(arg0, s32 *, 0x19C)` in call only: 460
- 2-arg form reading `M2C_FIELD(arg0, s32 *, 0x19C)` in **both** guard and call: **0** (byte-identical, verified by `fast_judge.py` and live `compile_and_diff`, revision `8a5bd4e53e63872ca76a`).

Hypothesis: IDO's `uopt`/`ugen` still CSEs the stored field back to `$a1` (no reload is emitted), but store-forwarding the field in both the branch condition and the call argument schedules `move $a0, $a1` ahead of `jal`, filling `beqz`'s delay slot instead of converting `beqz` into `beql` with `lw $ra` from the epilogue.

## Failed experiments (all 460-490 under `ido-7.1 -O2`)
Nested `if`s, early `return` / `goto` forms, `switch` on `0x1A8`, `register s32 arg1`, `void *arg1`, copying `arg1` to a local before the `if`, extracting `v = func_80318350(arg1)`, reading the field in the call only, `ido-5.3 -O2`, and `ido-7.1 -O3`.

## Automation
Implemented as Rust-only `decomp-repair` family `stored_param_guard_call_reread` (`RetroReversing/decomp-repair#3656`), verified to propose the exact 460 -> 0 child on `func_802D0C40`.
