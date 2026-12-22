---
title: "IDO -O1 sample loader: m2c's raw draft to exact by library steps"
kind: function
compiler: ido-5.3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 1009-instruction N64 sound routine that loads one sample a call: it takes the sample's record from a table of 0x10-byte
rows, reads it in pieces, and converts it in place (16-bit byte pairs swapped, 8-bit widened, with a short fade in `for` loops
of 16). IDO 5.3 `-O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul`, no profile change. The saved best stood at 14716.

The source change, and the measured result before and after (scores, `fast_judge.py`, then the app's `compile_and_diff`):

By hand: a rewrite with typed records and one local for each named frame slot was 1640 at first, 70 with the byte pair's
operands exchanged (`((s[1] << 8) & 0xFF00) + (s[0] & 0xFF)`), and 0 with the copy loops' steps as post-increments.

The same match from m2c's fresh draft with no hand edit, each step the best child of a greedy search over a short list of
decomp-repair families (new or extended in decomp-repair #4644 where marked):

| Step | Score |
| --- | --- |
| fresh draft | 21100 |
| `n = t - 1; if (t != 0) { do { ..; n -= 1; } while (n != 0); }` as `while (n--)` (`guarded_countdown_postdec_while`) | 18410 |
| `counted_do_while_step_for` | 16139 |
| m2c's `temp_*` written where they are read, all at once (`m2c_temps_written_in_place`, new) | 13701 |
| `byte_row_product_subscript_base_first` | 9970 |
| `F(p, M2C_UNK **, K) = F(p, M2C_UNK **, K) + n` as `F(p, s32 *, K) += n` (`m2c_unknown_pointer_member_byte_step`, new) | 7717 |
| the first fade loop as a `for` (`stepped_copy_do_while_for`, extended) | 6526 |
| temporaries again, now readable after the loop changed | 5653 |
| `allocation_lever` | 4335 |
| the second fade loop | 2947 |
| `m2c_spill_home_names` | 2130 |
| `F(p, s8 *, 9) = 0xFF` through `u8 *` (`m2c_byte_store_full_mask_unsigned`, new) | 1530 |
| `s32 p` read as `*(s32 *)(p + (E * 2))` as `s16 *p`, `p[E]` (`m2c_halfword_scaled_sum_subscripts`, new) | 1060 |
| `pointer_byte_step_all` | 630 |
| `(s8) *(s32 *)(..)` as `*(s8 *)(..)` (`m2c_signed_byte_read_as_word`, new) | 330 |
| `a = 0; b = p[n] >> 4;` the other way round (`m2c_zero_local_after_loaded_byte`, new) | 90 |
| `*d = F(s, s8 *, 0); d += 1; s += 1;` as `*d++ = *(s8 *) s++;` (`cursor_store_step_postinc`, extended) | 20 |
| `memory_equality_operand_swap` | 0 |

- **A fresh draft was the better start than the saved best.** The old library took the saved best from 14716 only to 14652 in a
  400-judgement chain; the higher-scoring fresh draft kept m2c's plain shapes, which the families recognise.
- **m2c's temporaries are wrong together.** `-O1` gives a named temporary a frame home, a store and a reload, and keeps an
  unnamed common subexpression in one register within a block. Written in place in one child they pay at once.
- **`sb $zero` between a load and the shift of the loaded byte** (`lb $t4; sb $zero, 0x2F($sp); sra $t5, $t4, 4`) is as1
  filling the load's delay slot: the clear was written after that statement, not before as m2c lists it.
- **0xFF stored through `s8 *` loads -1** (`addiu $t6, $zero, -1`); where the target loads 0xFF the member is unsigned.

Failed experiments that would otherwise be repeated:

- The halfword reads at -2 as `((s16 *) p)[(E) - 1]`, a cast at each read with `s32 p` left alone: 330 -> 1595. The local
  declared `s16 *` with `p[E - 1]`: 330 -> 260.
- The same search without `pointer_byte_step_all` (m2c's byte count `d += 2` left on an `s16 *`) stops at 2045, without
  `allocation_lever` at 1580 (the byte pair's operand order).

What is controlled evidence and what is one function:

The table is one function, each row measured by the isolated judge; the hand-written source is what the app accepted as byte
identical. Why IDO and as1 follow these spellings is inferred from the compiled output, not read in the compiler.
