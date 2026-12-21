---
title: IDO 7.1 -O2 spurious leading float call arguments on debugPrintf inflate O32 frame
kind: function
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-21
---

## Function and symptom

`func_802AFC48` in `aero-fighters-assaul` (N64, 54 instructions), compiled with `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`.

The saved best (score `467`) had a `0x28` stack frame against the target's `0x20` (`$ra` at `0x14($sp)`, `f32` spill at `0x1c($sp)`, `$a0` home at `0x20($sp)`). Earlier sessions spent 79 attempts trying to shrink the frame via local types, void parameter signatures, and inline calls without noticing the call signature of `debugPrintf`:

```c
s32 debugPrintf(f32, f32, s32 *, s32, s32);
/* ... */
debugPrintf(D_803481CC, temp_fa1, &D_80326604, temp_a1, D_803265FC);
```

In the target assembly, `$a0` holds `&D_80326604` (`"TIME ACTIVE: %d minutes    %d iterations\n"`), `$a1` holds `D_80326600 + 1`, and `$a2` holds `D_803265FC`. Because `$fa0` (`$f12`) and `$fa1` (`$f14`) happened to be live right before `jal debugPrintf`, m2c hallucinated two leading `f32` parameters. Under MIPS O32, those two bogus leading floats pushed the 3 real integer/pointer arguments into `$a2`, `$a3`, and stack slot `0x10($sp)`, inflating the frame by `+8` bytes (`0x28` vs `0x20`).

## Source change and measured result

1. Drop the two spurious leading `f32` parameters from `debugPrintf`'s prototype and call site (`s32 debugPrintf(s32 *, s32, s32);` / `void debugPrintf(void *, ...);`, calling `debugPrintf(&D_80326604, ...)`):
   - On `best.c` (keeping the `{ s32 old, add, sum; ... do { ... } while (0); }` tail scaffolding): `467 -> 20` (4 regalloc rows remaining on the tail).
   - Dropping only 1 leading `f32`: `467 -> 90`.
2. Replace the tail scaffolding with plain `D_803265FC += 1;` (and drop unused `temp_a1`): `20 -> 0` (byte-identical, verified by the app judge).

## Failed experiments that would otherwise be repeated

- Removing `temp_a1`, dropping `temp_fa1` / inlining `getTimerSeconds(0)` (`2880`), changing `func_802AFC48(s32 arg0)` to `(void)` (`571`), or taking `&arg0` (`472`) all leave the frame at `0x28` as long as `debugPrintf` still has 5 arguments.

## Controlled evidence vs single function

- Single-function verified match on `func_802AFC48` (`467 -> 20 -> 0`).
- Generalized as Rust-only `decomp-repair` family `leading_float_call_arg_drop` (PR `RetroReversing/decomp-repair#3790`), which drops 1 or 2 leading scalar float (`f32`/`f64`) parameters from a callee's local prototype (when followed by at least one non-float fixed parameter, skipping float pointers) and all matching call sites in the function.
