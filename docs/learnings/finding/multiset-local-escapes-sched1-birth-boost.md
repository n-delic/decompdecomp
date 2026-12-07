---
title: A local set twice escapes sched1's birth boost (shifted term, narrow OR)
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-05
---

What the function (or case) looked like and the exact compiler and flags:

An N64 sound function (99 instructions, KMC GCC 2.7.2, the function's own profile) that starts a voice parameter
ramp: `scaled = (f30 * note byte 2) >> 7 + (note byte 1 << 16)`, a clamp, a 16-bit curve id built from two note
bytes, and a curve lookup. The last rows were register-only: in the block after the multiply the target has the byte
in `$v0`, the field in `$v1`, `mflo $v1`, `srl $s0, $v1, 7` (the shift straight into `scaled`) and the other byte in
`$v0`; every plain spelling gave the two loads (and the shifted byte) the other register.

The source change, and the measured result before and after (scores, the judge used):

Isolated judge (`fast_judge.py`), confirmed by the app's `compile_and_diff` (byte-identical, linked):
- The saved best (80) built the curve id with its bytes swapped (`(w >> 24) | (b7 << 8)`): unfaithful. The faithful
  `id = ((w >> 24) << 8) | note->b7;` into a `u16` lost the target's `andi 0xffff` (533). Written as two statements,
  `id = note->b7; id |= (w >> 24) << 8;`, the local is set twice, combine has no single-set nonzero-bits for it, and
  the `andi` stays (533 -> 60). decomp-repair `narrow_or_two_step`.
- `entry = (u8 *) (index + (s32) curve)` with `d = (entry[1] - entry[0]) * frac; target = (entry[0] << 16) + d;`
  (60 -> 10; both edits only together).
- `scaled = (u32) (f30 * b2) >> 7; { u32 hi = b1; hi <<= 16; scaled += hi; }` (10 -> 0). sched.c's
  `birthing_insn_p` launches an insn whose destination pseudo is set exactly once as soon as it is ready; a
  single-set `t = b1 << 16` (or the anonymous shift) puts the `sll` after the `srl`, and local-alloc's priorities
  (`floor_log2 (refs) * refs / life`, ties by quantity number) then give the field/product chain `$v0`. `hi` set twice
  is not boosted, the `sll` comes before the `srl`, the byte's quantity outranks the product chain and the target's
  registers follow. decomp-repair `shift_term_staged_local`.
- Same lesson for a word load the target schedules early: `w = note->w0;` boosted (set once) sits after the add; a
  `w` that the function sets again later (reused for `frac`) moved it up, but that alone did not fix the registers.

Failed experiments that would otherwise be repeated:

Mult operand order, `(u32)` casts, block-scoped `u8`/`s32` copies of either load, `* 0x10000` for `<< 16`, the hi
term in a function-wide local (`index`, `frac`, `w`: global, worse), `do { } while (0)` around either statement
(340+), and a 288-candidate grid over those spellings all stayed at 10 or worse. prove_chain (all families,
`--combine 8`) found nothing from 10.

What is controlled evidence and what is one function:

One function. The scheduler rule is read from gcc-2.7.2 `sched.c`; that it decides these rows is a hypothesis
supported by the `-dS` orders (the twice-set local moved the `sll` ahead of the `srl` exactly as predicted).
