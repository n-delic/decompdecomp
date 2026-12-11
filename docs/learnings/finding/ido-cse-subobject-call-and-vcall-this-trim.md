---
title: IDO 7.1 CSE subobject call collapse, vcall trailing-this trim, and temp_v0 split
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: observation
date: 2026-12-11
---

## What the function looked like

N64 `aero-fighters-assaul` `func_802A0D08` (58 instructions), compiled with
`ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`.

The target calls a 1-arg subobject method `func_802921A4(arg0 + 0x70)` and then passes `arg0 + 0x70` again as the
3rd argument to `func_802AA418(*(s32 *)(arg0 + 0x14), 0, arg0 + 0x70)`. IDO computes the CSE `arg0 + 0x70` directly
into `$a2`, copies it to `$a0`, and spills `$a2` in the delay slot (`addiu $a2, $a0, 0x70; or $a0, $a2, $zero;
jal func_802921A4; sw $a2, 0x24($sp)`). m2c misread the live argument registers as a 4-arg call
`func_802921A4(arg0, arg1, (arg0 + 0x70), (arg0 + 0x70))`.

Later in the function, IDO loads `arg3` from `0x3C($sp)` into `$a2` as a scratch register to read the vtable at
`0x1A0($a2)` and form the adjusted `this` pointer (`addu $a0, $t7, $a2`) for a 2-arg virtual call. m2c misread the
live `$a2` as a hallucinated 3rd argument `arg3` on the virtual call.

The saved best (score 10) had accumulated `arg0_in` / `arg0 = arg0_in; arg0_in = 0;` and `do { ... } while (0);`
scaffolding around the bogus 4-arg call and reused a single `void *temp_v0;` local across both the vtable pointer
and a later `func_802AED6C` return value.

## Source change and measured results

Measured with the app's judge (`fast_judge.py` and live `compile_and_diff`, same `ido-7.1` profile):

- Saved best (4-arg call + 3-arg vcall + `arg0_in`/`do{}while(0)` scaffolding + single `temp_v0`): **10**
- Collapsing `func_802921A4` to 1 arg alone (keeping scaffolding): **60**
- Stripping `arg0_in` / `do{}while(0)` scaffolding alone (`plain.c`): **2106**
- Collapsing `func_802921A4` to 1 arg + stripping scaffolding + dropping hallucinated 3rd `arg3` from the virtual
  call: **9** (every instruction and register matches; only stack frame is `0x28` vs target `0x30`)
- Also splitting reused `temp_v0` into `void *temp_v0;` and `void *temp_v0_2;` (restoring the 4-byte IDO local slot
  that rounds the frame from `0x28` to `0x30`, matching neighbours `func_803014CC` and `func_802B2A94`): **0**
  (byte-identical, zero scaffolding, no compiler profile change)

Implemented as Rust-only `decomp-repair` module `call_cse_subobject_collapse`
(RetroReversing/decomp-repair#2936), which emits the combined sequence directly from the saved best
(`best.c` 10 -> 0 in 2.8 ms).

## Failed experiments

- Passing `arg0_in + 0x70` with 3 args `(arg0_in + 0x70, arg1, arg0_in + 0x70)` scored 525–2245.
- Compiling the 1-local form under `ido-7.1-ncc` (`edgcpfe`) also scored 0 because `edgcpfe` adds an extra 4-byte
  frame slot, but checking the `ido-7.1` diff (score 9, stack-only `-0x28` vs `-0x30`) showed that the function
  belongs to the project's default `ido-7.1` profile and simply needed the split `temp_v0` / `temp_v0_2` local.

## Scope of evidence

One function (`func_802A0D08`, confirmed by two matched neighbours `func_803014CC` and `func_802B2A94` using the
same `ido-7.1` profile and `temp_v0`/`temp_v0_2` split); the compiler explanation of IDO's CSE `$a2` spill and
vcall `$a2` scratch use is an observation from the target assembly and compiled diffs (IDO source is proprietary).
