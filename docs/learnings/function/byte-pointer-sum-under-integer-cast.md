---
title: An element address under an integer cast matched as a base-first integer sum (IDO)
kind: function
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: observation
date: 2026-12-07
---

What the function (or case) looked like and the exact compiler and flags:

An 81-instruction spline-segment step in an IDO-built N64 game: three calls that pass `a3 - 0x38`, `a3 - 0x1C`,
`a3` and `a3 + 0x1C` for `a3`, the address of record `i` (0x1C bytes each) in the `u8 *` argument. The saved best
wrote `a3 = (s32) (arg0 + temp_s1 * 0x1C);` and scored 10: the two `addu` rows had their operands swapped
(target `addu $a3,$s0,$t8`, base first).

The source change, and the measured result before and after (scores, the judge used):

`a3 = (u8 *) ((s32) arg0 + temp_s1 * 0x1C);` (or `(s32) ((s32) arg0 + ...)`): 10 -> 0, app judge. The pointer sum
puts the scaled index first; the integer sum keeps the written order. `&arg0[temp_s1 * 0x1C]` stays at 10.

The permuter's `byte_pointer_sum_int_first` already wrote this rewrite, but only under a pointer cast; `prove_chain
--families all` stopped at 4. decomp-repair #2775 lets it fire under `s32`/`u32`/`int`/`unsigned`/`intptr_t` casts.

Other matches from the same batch, same compiler (all 10 -> 0, app judge):
- A constructor-like initialiser storing 1.0, 0.35 and zeros: the extern `f32` it read was a rodata constant; written
  as `0.35f`, then the member stores in the order `[0]`, `[2]`, `[1]`, `[3..7]` (a 24-order grid).
- A flag check through a pointer stored just before: `arg0->p = G; p = arg0->p;` (read the stored field back into a
  pointer local) and the flag bytes inline: no local was one temp too many (20), a local for the flag byte put it in
  `$v0` (10).
- A long init routine whose last store went through `arg0->p` again: `p = arg0->p; *(f32 *)(p + 0x7160) = 8.0f;` on
  one source line (two lines: 60, the inline re-read: 10), as the IDO line-boundary scheduling note says.

Failed experiments that would otherwise be repeated:

Splitting `s32 off = temp_s1 * 0x1C` out did not change the operand order.

What is controlled evidence and what is one function:

Each is one function; the store-order and line-placement steps are the known IDO behaviours, not new rules.
