---
title: IDO -O2: MIPS O32 all-float call with m2c stray leading arg0
kind: function
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

- `aero-fighters-assaul` (N64), `func_802CD738` (26 instructions), compiled with
  `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`.
- Target assembly loads `$fa0 = 0.0f` (`mtc1 $zero, $fa0`), `$a3 = 255.0f` (`lui $a3, 0x437F`),
  `$a2 = 0.0f` (`mfc1 $a2, $fa0`), and `$fa1 = 0.0f` (`mov.s $fa1, $fa0` in the `jal` delay slot)
  without writing `$a0` or `$a1`. That is a MIPS O32 `(f32, f32, f32, f32)` call (`setPrimColor(0.0f, 0.0f, 0.0f, 255.0f)`).
- Because `$a0` was still live from the caller's entry (`void *arg0`), m2c hallucinated `arg0` as the
  callee's first argument (`s32 func_80221F44(void *arg0, f32 a1, f32 a2, f32 a3);` and
  `func_80221F44(arg0, 0.0f, 0.0f, 255.0f);`). The caller also kept an unused `s32 arg1` parameter
  that emitted an extra `sw $a1, 0x1c($sp)` at entry.

The source change, and the measured result before and after (scores, the judge used):

- Saved best (`fast_judge.py`): **420**.
- Applying `decomprepair` family `o32_float_leading_arg` (RetroReversing/decomp-repair#3775) —
  retyping parameter 0 to `f32` and replacing stray `arg0` with `0.0f` from `mtc1 $zero, $fa0`:
  **420 -> 130** (only the extra `sw $a1, 0x1c($sp)` from unused `arg1` remained).
- Dropping unused `s32 arg1` from `func_802CD738(void *arg0)`: **130 -> 0** (byte-identical).
- Because `arg0` is no longer passed to `func_80221F44`, IDO `-O2` automatically spills `$a0` to its
  caller home slot `0x18($sp)` at entry and emits `beql` with `lw $ra, 0x14($sp)` in both delay slots.

Failed experiments that would otherwise be repeated:

- Earlier attempts kept `void *arg0` as parameter 0 of `func_80221F44` and tried `(void *, s32, f32, f32)`
  or `(void *, s32, f32, s32)` with `0x437F0000`, `f32 zero = 0.0f`, or `void *arg0_in` entry-spill
  workarounds (scores 510–920). None can emit `$fa0`/`$fa1` in MIPS O32 when parameter 0 is an integer/pointer.

What is controlled evidence and what is one function:

- Verified on one function (`func_802CD738`) with `fast_judge.py` and `decomprepair propose --only o32_float_leading_arg`.
- The underlying MIPS O32 ABI rule (leading `f32` goes in `$fa0`/`$f12`, never writing `$a0`, which
  causes m2c to pass caller `arg0`) is general across MIPS O32 targets and is now implemented in
  `decomp-repair` as `o32_float_leading_arg` (RetroReversing/decomp-repair#3775).
