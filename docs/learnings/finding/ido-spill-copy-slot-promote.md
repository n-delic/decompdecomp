---
title: IDO 7.1 spill home slot follows copy-propagated variable's declaration order
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: observation
date: 2026-12-11
---

## Symptom

On an N64 `ido-7.1` function (`-O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`, 71 instructions), the saved best scored 2 with only a single stack-offset mismatch: the target spilled a float live across a call to `0x84($sp)` (above a `0x40`-byte local array at `0x44($sp)`), while the candidate spilled it to `0x40($sp)` (below the array) even though the `0x84` slot was already reserved in the `0x88`-byte frame:

```c
f32 sp84;
char sp44[0x40];
f32 var_fv0;
...
var_fv0 = (cond) ? 2.5f : -2.5f;
sp84 = var_fv0;
callee1(arg0, sp44);
callee2(sp44, sp84, ...);
```

IDO 7.1 assigns stack home slots to local variables from the top of the frame downward in declaration order. Here `sp84` reserved `0x84($sp)`, `sp44` took `0x44..0x83($sp)`, and `var_fv0` took `0x40($sp)`. Because `sp84 = var_fv0;` is a plain copy, IDO copy-propagated `var_fv0` into `callee2` and spilled `var_fv0` to `var_fv0`'s own lower home slot (`0x40($sp)`), leaving `0x84($sp)` unused.

## Source change and measured result

Fold `sp84 = var_fv0;` into `var_fv0` **and** move `f32 var_fv0;` into `sp84`'s declaration slot above `char sp44[0x40];`:

```c
f32 var_fv0;
char sp44[0x40];
...
callee1(arg0, sp44);
callee2(sp44, var_fv0, ...);
```

- Judge: `fast_judge.py` and app `compile_and_diff` (`ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`).
- Score: `2 -> 0` (byte-identical) in one step.
- Automated in `decomp-repair` as the Rust-only family `spill_copy_slot_promote` (RetroReversing/decomp-repair#2867).

## Failed experiments that would otherwise be repeated

- Swapping declaration order (`char sp44[0x40]` first, then `f32 sp84`): moves `sp44` to `0x48($sp)` while `var_fv0` stays at `0x40($sp)` (score 5).
- Moving `f32 var_fv0;` to the front without dropping `f32 sp84;` (`declaration_front`, `priority_tie_declaration_order`): keeps both `f32` slots above `sp44`, shifting `sp44` down.
- Merging `sp84` into `var_fv0` at `var_fv0`'s original declaration position (`float_local_merge`): drops `sp84` but leaves `var_fv0` below `sp44` (score 5).
- Adding padding locals or resizing `sp44` (`0x44` / `0x3C`): grows the frame or shifts `sp44` (scores 5–11).

## Scope of evidence

Observed and verified on one 71-instruction IDO 7.1 function (`aero-fighters-assaul/func_802C22F4`). The underlying mechanism (IDO laying out local homes top-down in declaration order and spilling a copy-propagated scalar to the source variable's home) is a general IDO 7.1 behavior; `spill_copy_slot_promote` generalizes it to any same-type scalar copy `dst = src;` where `dst` is declared earlier than `src`.
