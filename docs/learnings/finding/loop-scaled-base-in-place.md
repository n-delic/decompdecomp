---
title: A parameter scaled for a loop index stays in one register when scaled in place
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-23
---

A setup function (89 instructions, N64, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2 -g`) computes
`(arg1 * 2 + i) * 0xD80` in a three-pass loop. The target copies `arg1` to `$s6` at entry and shifts that register in
place before the loop (`move $s6,$a1` ... `sll $s6,$s6,1`).

- `(arg1 * 2 + i)` written in the loop: the hoisted product gets a register of its own (`move $s2,$a1; sll $s6,$s2,1`), 70.
- A new local `base = arg1 * 2;` just before the loop: 10 (the same two register rows).
- `base = arg1; base *= 2;` both just before the loop: 95.
- `arg1 *= 2;` before the loop and `(arg1 + i)`: 0. A copy `base = arg1;` at the top with `base *= 2;` before the loop: 0 too
  (the source submitted).

decomp-repair rule `loop_scaled_base_in_place` writes the first form's fix (only when the variable is not read after the loop).

One function; the scores are the app judge's verdicts in isolation.
