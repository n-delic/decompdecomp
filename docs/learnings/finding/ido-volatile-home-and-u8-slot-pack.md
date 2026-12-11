---
title: IDO 7.1 unused parameter home via volatile and u8 local packing
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-11
families: ido_volatile_home_pack
---

What the function (or case) looked like and the exact compiler and flags:

An N64 function (`func_802AB7A0`, 24 instructions, `aero-fighters-assaul`) compiled with
`ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`.
The target homes an unused `s32` parameter (`sw $a0, 0x20($sp)`), saves `$ra` at `0x14($sp)`,
spills a `u8` local at `0x1F($sp)` and its promoted `(s32)` value at `0x18($sp)`, and uses a
`0x20`-byte frame (`addiu $sp, $sp, -0x20`). The saved best (score 3) matched every body
instruction but used a `0x30` frame (`sw $a0, 0x30($sp)`) because it declared
`int *__repair_home0 = &arg0;`, a dead `register int sp18;`, a relay `u8 sp1F;`, and
`register unsigned long var_v1;` (returned via `var_v1 & 0xFF`).

The source change, and the measured result before and after (scores, the judge used):

Four combined changes shrunk the IDO 7.1 frame from `0x30` to `0x20` while keeping the exact
spill slots (`0x1F($sp)` and `0x18($sp)`), verified with both `fast_judge` and the app's
`compile_and_diff` (score 3 -> 0, byte-identical):

1. Replace unused `int *__repair_home0 = &arg0;` with `volatile s32 arg0` in the signature:
   IDO still emits `sw $a0, framesize($sp)` on entry without reserving a 4-byte local slot for
   the home pointer (a 4-byte by-value struct parameter `typedef struct { s32 a; } Arg0;`
   produced the same exact match).
2. Remove the dead write-only local `register int sp18; sp18 = temp_a1;` and fold the immutable
   relay `u8 sp1F; sp1F = temp_a1;` into `temp_a1`.
3. Narrow `register unsigned long var_v1;` (assigned only `0` and `1`, returned as
   `var_v1 & 0xFF`) to `u8 var_v1;` so `u8 temp_a1;` and `u8 var_v1;` pack into one 4-byte word
   (`0x1E..0x1F`) instead of taking an extra 4-byte slot (`0x20..0x23`).
4. Declare `u8 temp_a1;` before `u8 var_v1;`: IDO assigns `u8` slots from the top of the word
   downward, so `u8 temp_a1; u8 var_v1;` puts `temp_a1` at `0x1F($sp)` (score 0) whereas
   `u8 var_v1; u8 temp_a1;` puts `temp_a1` at `0x1E($sp)` (score 2).

Failed experiments that would otherwise be repeated:

- Removing `int *__repair_home0` alone or replacing it with `(void)&arg0;` / `volatile s32 arg0`
  while keeping `register unsigned long var_v1;` leaves the frame at `0x28` (score 3-7) because
  `var_v1` still occupies a 4-byte stack slot even with `register`.
- Eliminating `var_v1` entirely (`return 1;` / `return 0;` or a ternary with `u8` return type)
  either altered branch/return codegen (score 435-667) or kept a `0x28` frame (score 7).
- Changing `var_v1` to `u8` while keeping `u8 var_v1;` before `u8 temp_a1;` hits the exact
  `0x20` frame but puts the byte spill at `0x1E($sp)` instead of `0x1F($sp)` (score 2).

What is controlled evidence and what is one function:

The `0x30` -> `0x28` -> `0x20` progression and the `0x1E` vs `0x1F` declaration-order effect
were measured on one function (`func_802AB7A0`) under `ido-7.1 -O2 -mips2` with the exact judge.
`decomp-repair` family `ido_volatile_home_pack` (PR RetroReversing/decomp-repair#2873) reproduces
the match directly from the saved best (child 0: score 2, child 1: score 0).
