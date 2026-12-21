---
title: IDO 7.1 NCC call-result equality flips beq/bne operand order when assigned to a local
kind: finding
compiler: ido-7.1-ncc -O2 -mips2 -G 0 -non_shared -Wab,-r4300_mul
evidence: verified
date: 2026-12-21
families: [call_result_eq_var_temp]
---

## Case

`aero-fighters-assaul/func_803187BC` (`updateVehicleObject`, 270 instructions, N64) had a saved `ido-7.1 -O2` C m2c best at score `668`. The function makes 15 virtual calls across two vtables (`Obj` at `+0x1A0` and `SubObj` at `+0xD8`), uses two `0x40`-byte `Mtx4` stack matrices (`sp90` at `0x90($sp)`, `sp38` at `0x38($sp)`), and compares `arg0` (`$s0`) against two calls to `getObjectSlot(gVehicleManager, 0)` and `getObjectSlot(gVehicleManager, 1)`.

Under `ido-7.1 -O2` C, the function hit an irreducible register-vs-stack tradeoff:
- Separate per-call `void *temp_v0_*` locals gave `$v0`/`$v1` for all virtual calls (`668 -> 76`, only 7 regalloc diffs), but `cfe` reserved a 4-byte stack slot per declared local, inflating the frame from `0xD0` to `0x128`.
- Reusing one `void *temp_v0` and `u8 *temp_v1` matched the exact `0xD0` frame and every stack offset (`0` stack diffs), but `uopt` promoted `temp_v0`/`temp_v1` to `$v1`/`$a3` instead of `$v0`/`$v1` (`score 320`, 64 regalloc diffs).

Switching to `ido-7.1-ncc -O2 -mips2 -G 0 -non_shared -Wab,-r4300_mul` with real C++ classes (`SubObj` with vptr at `+0xD8`, `Obj` with vptr at `+0x1A0`, and **declaration-only** `virtual ...;` methods so `suggest` sees `func_803187BC` as the sole function definition) immediately eliminated all 64 vtable regalloc diffs (`668 -> 48 -> 16 -> 10`), leaving only two `beq`/`bne` operand-order rows out of 270 instructions:

```asm
TARGET                  | YOURS
beq $s0, $v0, 0x10c     | beq $v0, $s0, 0x10c
bne $s0, $v0, 0x120     | bne $v0, $s0, 0x120
```

## Source change and measured result

Comparing `arg0` directly against the call return emitted `beq $v0, $s0` / `bne $v0, $s0` regardless of operand order (`arg0 == getObjectSlot(...)` or `getObjectSlot(...) == arg0`). Assigning the call return to an existing local (`t1`) inside the comparison makes `uopt` compare two named variables (`arg0` first) without adding any stack slot:

```cpp
if ((arg0 == (Obj *)(t1 = (s32)getObjectSlot(gVehicleManager, 0))) ||
    (arg0 == (Obj *)(t1 = (s32)getObjectSlot(gVehicleManager, 1)))) {
    triggerVehicleRumble(gVehicleManager, arg0, 0.5f);
}
```

Measured scores (`fast_judge.py` and live app `suggest`):
- `ido-7.1 -O2` saved best -> post-call reloads (`arg0->0xC` after `getSubObjectF32`, `arg0->0x8C` after `vf_5C`) + `Mtx4` arrays: **668 -> 76** (41 stack, 7 regalloc).
- `ido-7.1-ncc -O2` real C++ `SubObj`/`Obj` virtual classes: **48** (38 stack, 2 regalloc) -> **16** -> **10** (only `beq/bne $v0, $s0`).
- `arg0 == (Obj *)(t1 = (s32)getObjectSlot(...))` with declaration-only virtuals: **10 -> 0** (byte-identical exact match, applied per-function via `suggest` and verified `matched` score `0`).

## Failed experiments that would otherwise be repeated

- Reversing operands (`getObjectSlot(...) == arg0`), De Morgan negation (`!((arg0 != ...) && (arg0 != ...))`), casting both sides to `u32`, `-O3`, and `goto` split: all stayed at **10** (`beq $v0, $s0`).
- Assigning `t1 = (s32)getObjectSlot(...)` in an `if`/`else` chain: duplicated `triggerVehicleRumble` (**900**).
- Reversing the assignment comparison (`(Obj *)(t1 = ...) == arg0`): stayed at **10** (`beq $v0, $s0`).
- Leaving inline `{}` bodies on dummy `virtual` methods in `SubObj`/`Obj`: `fast_judge.py` scored `0`, but app `suggest` rejected auto-apply with `Additional function definitions remain`. Changing `{}` to `;` fixed it immediately.

## Scope

One 270-instruction N64 C++ function (`aero-fighters-assaul/func_803187BC`, `updateVehicleObject`) verified byte-identical in `fast_judge.py` and the live app (`ido-7.1-ncc -O2`).
