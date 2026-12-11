---
title: IDO 7.1 unused parameter passthrough and chained _in copy-clobber removal
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-11
families: unused_param_passthrough
---

What the function (or case) looked like and the exact compiler and flags:

An N64 function (`func_8029583C`, 23 instructions, `aero-fighters-assaul`) compiled with
`ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`.
The target prologue allocates a `0x18`-byte frame (`addiu $sp, $sp, -0x18`), saves `$ra` at
`0x14($sp)`, and homes `$a0` at `0x18($sp)` and `$a2` at `0x20($sp)` while leaving `$a1`
unhomed. Before `jal func_80287E54`, `$a1` is untouched from entry and the callee
(`func_80287E54`) immediately dispatches on `$a1` (`0x1A7`, `0x1CC`).

The saved best (score 13) declared `void func_8029583C(void *arg0_in_in, s32 arg1, s32 arg2)`
with a two-level parameter-copy-clobber chain (`arg0_in = arg0_in_in; arg0_in_in = 0;
arg0 = arg0_in; arg0_in = 0;`) and omitted `arg1` from `func_80287E54(arg0->field_F0)`. That
chain inflated the frame from `0x18` to `0x20` and suppressed `$a0`'s entry home store while
leaving `arg1` homed at `0x24($sp)`.

The source change, and the measured result before and after (scores, the judge used):

Two combined edits closed the match from score 13 to 0 (byte-identical), verified with both
`fast_judge.py` and the live app's `compile_and_diff` (revision `efadea1fcb6c30489f27`,
case `#51539608518`):

1. Collapse the chained `arg0_in_in -> arg0_in -> arg0` copy-and-zero-clobber scaffold back to
   `arg0` directly in the signature (restoring the `0x18` frame and `$a0`'s entry home store).
2. Pass the live entry parameter `arg1` as the second argument to `func_80287E54(arg0->field_F0, arg1)`
   (removing the unused-parameter home store `sw $a1, 0x1c($sp)`).

Failed experiments that would otherwise be repeated:

- Removing the `arg0_in_in`/`arg0_in` scaffold alone (leaving `arg1` unused) regressed score
  13 -> 120 because IDO 7.1 still homed unused `$a1` at `0x1c($sp)` alongside `$a0` and `$a2`.
- Changing `arg1`'s type (`s16`, `u16`, `u8`, `f32`, `s64`), marking it `register`, assigning
  `arg1 = 0;`, or compiling under `ido-7.1-ncc` with unnamed `s32` parameters all kept
  `sw $a1, 0x1c($sp)` (or `sw $a3, 0x24($sp)` for `s64`) at score 120-130.

What is controlled evidence and what is one function:

Measured on one function (`func_8029583C`, `aero-fighters-assaul`) under
`ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`.
`decomp-repair` family `unused_param_passthrough` (PR RetroReversing/decomp-repair#2946)
reproduces the exact 13 -> 0 match directly on the saved best as child 0.
