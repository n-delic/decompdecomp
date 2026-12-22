---
title: An outer loop's argument local written in the inner call moves the eliminated counter's end bound into the loop (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 154-instruction N64 initialiser (KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`): for each group, zero two float
arrays, copy two fields of a 0x30-byte record, then for 24 slots allocate a record (`f(n, 0, tag, &name, flags)`, with
`flags = (1 << i) | 0x2200`), store it, and fill 3 or 4 of its elements' bytes from a table. The target computes the
middle loop's end pointer at its compare (`addiu $v1, $s6, 0x60; slt $v0, $s1, $v1` inside the loop, then
`move $s6, $v1` after it), keeps the group count in `$s7` and a float array's pointer in `$fp`, and spills `flags`
once (`sw $v0, 0x2C($sp)`, `lw $t0, 0x2C($sp)` before each call). Frame 0x78.

The source change, and the measured result before and after (scores, the judge used):

Measured with the app's judge (`fast_judge.py`, then `compile_and_diff`), from a typed rewrite at 2254:

| edit | alone | together |
| :-- | --: | --: |
| `flags` written in the call inside the slot loop, its assignment dropped | 255 | 255 |
| the tag local `s16` set to -1 as `u16`, passed as `(s16) tag` (or through the callee's `s16` prototype) | 2054 | 55 |
| `count = 1; if (mode != 2) { count = N; }` as `if (mode == 2) { count = 1; } else { count = N; }` | | 0 |

Why the first edit: loop.c's `maybe_eliminate_biv` replaces the slot counter's exit test with the reduced pointer and
computes the new end value at `where = threshold >= insn_count ? loop_start : p`, threshold
`(loop_has_call ? 1 : 2) * (3 + n_non_fixed_regs)`. `insn_count` is counted before invariants are moved, so the
`flags` expression inside the loop (moved out again, and spilled) pushes the count over the threshold and the end
pointer is computed at the compare instead of in a preheader register. That register then holds the float array's
pointer, which had been spilled (frame 0x80 -> 0x78). The `u16` tag: GCC 2.7.2 keeps a halfword constant
zero-extended for an unsigned short, so `-1` is built with `ori $v0, $zero, 0xFFFF`; the read stays `lh` through the
`s16` parameter. The last step is a priority tie in global.c: count 8 refs / 100 live (0.240) against the pointer's
7 / 58 (0.241); the `if`/`else` gives count the higher one.

Also part of the match: the `0.0f` stores chained (`A[i] = B[i] = 0.0f;` keeps 0.0 in `$f20`; two statements store
`$zero`), and the unaligned four-byte name copy (`lwl/lwr`, `swl/swr` to the frame, then an aligned word copy to a
second local) is `memcpy(&a, D, 4); b = a;` (GCC's inline memcpy takes the smaller alignment of the two sides).

decomp-repair #4543: rules `outer_loop_argument_into_inner_call` and `halfword_minus_one_unsigned_local`; with
`default_into_else`, `prove_chain.py` goes 2254 -> 255 -> 55 -> 0.

Failed experiments that would otherwise be repeated:

- The `if`/`else` around `n = 4; if (t < 0) n = 3;`, a ternary, `setRecordField6` given the stored slot instead of the
  local: all compile identically (the bound placement does not depend on them).
- Declaration order and an `s16` or `u16` count: no help (`s16` 1980).
- `u16` tag without the `s16` read: `lhu` at the call.

What is controlled evidence and what is one function:

One function. The loop.c threshold rule is read from the 2.7.2 source and agrees with the measured placement; the
priority numbers are from the `-dg` dump (`explain_regs.py`).
