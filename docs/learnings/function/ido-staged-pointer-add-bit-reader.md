---
title: IDO -O2 bit reader: two-statement pointer advance (`ptr = base; ptr += off;`) fixes `addu` operand order and eliminates `$s0` spill
kind: function
compiler: IDO 7.1 -O2
evidence: observation
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

- `aero-fighters-assaul` `func_8030AABC` (132 instructions, leaf bit-stream reader loop unrolled 4x by IDO 7.1).
- Compiler and flags: `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`.
- The saved best (score 465, 93 register-allocation diffs, 0 opcode/layout diffs) kept `arg0_in`/`arg1_in`/`arg2_in` parameter-copy scaffolding, `do {} while (0);`, `pos = *arg1;`, and `temp = arg0[pos / 32];`. That kept `pos` in `$v1` and `temp` in `$t0` (uopt registers), whereas the target kept `pos` in `$t0`, the computed byte pointer in `$v1` (`addu $v1, $a0, $t6` with `$a0` first), and the `lbu` result in rotating ugen temporaries (`$t7`, `$t4`, `$t7`, `$t5`, `$t6`).

The source change, and the measured result before and after (scores, the judge used):

- Measured with `fast_judge.py` and confirmed byte-identical in the app (`compile_and_diff`, score 0):
  1. Saved best (`arg0_in` scaffolding + `pos = *arg1; temp = arg0[pos / 32];`): **465** (93 regalloc diffs).
  2. Replace `pos`/`temp` with `u8 *ptr; ptr = arg0 + (*arg1 / 32);` and keep only `u8 *arg0 = arg0_in;`: **25** (5 regalloc diffs: only `addu $v1, $t6, $a0` vs `addu $v1, $a0, $t6` across the 5 unrolled copies).
  3. Split `ptr = arg0 + (*arg1 / 32);` into two statements (`ptr = arg0; ptr += (*arg1 / 32);`) and drop `arg0_in` scaffolding completely: **0 (`byte-identical`)**.
- Automated as Rust-only `decomp-repair` family `ido_staged_pointer_add` (`RetroReversing/decomp-repair` PR #3785), which reaches score 0 in one step from both the saved best (465 -> 0) and the single-expression pointer-add form (25 -> 0).

Failed experiments that would otherwise be repeated:

- Removing `arg0_in` scaffolding alone from the saved best: 465 -> 1555 (spills `arg0` to `$s0`, adding an 8-byte stack frame).
- Inlining `pos` and `temp` directly (`arg0[*arg1 / 32]`): 465 -> 4770.
- Single-expression `ptr = arg0 + (*arg1 / 32);` without `arg0_in` scaffolding: 1950 (spills `arg0` to `$s0` and hoists `lw ($a2)`).
- Casts/commutations on the single-expression pointer add (`((u8 *)arg0) + ...`, `(u8 *)((s32)arg0 + ...)`, `&arg0[*arg1 / 32]`, `(*arg1 / 32) + arg0`, `void *arg0_in`, `u32 arg0_in`): all compiled identically to score 25 (`addu $v1, $t6, $a0`).
- Staging `off = *arg1 / 32; ptr = arg0 + off;` (or `ptr = arg0; ptr += off;`): 2150.

What is controlled evidence and what is one function:

- Single-function observation on `aero-fighters-assaul` `func_8030AABC` under `ido-7.1 -O2`. Splitting `ptr = base; ptr += off;` is a general C shape (hypothesis: in IDO uopt/ugen, separate assignment and `+=` keeps `base` as the left operand of `addu` and avoids displacing `arg0` from `$a0`).
