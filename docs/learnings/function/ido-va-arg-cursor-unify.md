---
title: ido va arg cursor unify
kind: function
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: observation
date: 2026-12-18
---

What the function (or case) looked like and the exact compiler and flags:

- `aero-fighters-assaul/func_8022FBDC` (`uvSobjProps`, 64 instructions, SGI IDO 7.1 `-O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`; also byte-identical under `ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul`).
- m2c decompiled the variadic function with four fixed parameters `(s32 arg0, s32 arg1, s32 arg2, s32 arg3)`, `var_v1 = &arg1;`, SSA-split `va_arg` alignment temporaries (`temp_v1 = ((s32)(((s8 *)var_v1) + 3)) & (~3); temp_v1_2 = temp_v1 + 4;`, per-branch `temp_v1_k = (temp_v1_2 + 3) & (~3); ... var_v1 = temp_v1_k + 4;`), and `switch (*((s32 *)temp_v1))` reusing `*((s32 *)temp_v1)` in `default:`.
- The saved best (score 272) had frame `0x18` with `$a0..$a3` homed at `0x18..0x24` instead of the target's `0x20` frame with `$a0..$a3` homed at `0x20..0x2c`.

The source change, and the measured result before and after (scores, the judge used):

- Measured with `fast_judge.py` (`ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`) and confirmed byte-identical in the app (`setup.py try`, rev `0202ab46f9a395d9ebc4`):
  1. `best.c` baseline: **272** (frame `0x18`, 31 regalloc, 7 stack, 1 operand, 1 extra `lw`).
  2. Prototype-only change (`variadic_prototype`: `(s32 arg0, ...)` + `(&arg0 + 1)`): **340** (fixes frame to `0x20`, but SSA-split `temp_v1_*` and `*((s32 *)temp_v1)` in `switch`/`default` keep extra address registers live and regress regalloc).
  3. Unified `char *` `va_arg` cursor + variadic prototype + captured `__va_tag = *((s32 *)var_v1)` + `var_v1 += 4` after each read (`va_arg_cursor_unify`, `RetroReversing/decomp-repair#3647`): **272 -> 120** (zero stack, operand, or order diffs; 24 regalloc remaining).
  4. Inline `int temp` in `case 2`: **120 -> 25** (frees `$a0` for the loop-invariant `-4` mask; 5 regalloc remaining in `case 3`).
  5. Drop redundant 64-bit mask `& 0xFFFFFFFFFFFFFFFF` in `case 3`: **25 -> 0** (byte-identical).

Failed experiments that would otherwise be repeated:

- Adding dummy/volatile locals (`volatile s32 pad[2]`, `s32 frame[4]`) to a 4-parameter non-variadic signature never reproduces IDO's `+8` variadic frame (`0x20` with `$a0..$a3` at `0x20..0x2c`); only a true `...` prototype does.
- Using a `va_arg` macro that advances `ap += 4` before computing the `<<` shift (`((s32 *)(ap = aligned + 4))[-1]`) emits `addiu $v1, $a0, 4; lw $t3, -4($v1)` (score 935) or schedules `addiu $v1, $v1, 4` before `b .L4c` (score 340); updating `ap += 4` after the statement that uses `*(s32 *)ap` puts `addiu $v1, $v1, 4` in the `b .L4c` delay slot.
- `while ((prop = va_arg(ap, s32)) != 0)` peels the first `va_arg` out of the loop (score 2705); an infinite loop (`while (1)` / `goto loop_3`) with `case 0: break/return;` matches the target's single aligned read at the loop head.

What is controlled evidence and what is one function:

- Controlled step-by-step ablation on `aero-fighters-assaul/func_8022FBDC` starting from saved best `272`: `va_arg_cursor_unify` alone `272 -> 120` (verified end-to-end via `decomprepair run va_arg_cursor_unify` + `fast_judge.py`), + inline `int temp` `120 -> 25`, + drop `& 0xFFFFFFFFFFFFFFFF` `25 -> 0`. Single function observation; `va_arg_cursor_unify` is general to m2c-decompiled MIPS IDO variadic functions.
