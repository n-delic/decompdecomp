---
title: IDO -O1 sample-bank loader: typed records at once, and the same match from m2c's draft by rules
kind: function
compiler: ido-5.3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

An 843-instruction N64 sound routine that loads a sample bank: a header and one record a sample read into the frame by
callees, a table of wave entries (0x14 bytes each, then side tables of words, then 12-byte loop records) reached through a
field of the state, and three sample formats converted in place. IDO 5.3 `-O1 -mips1 -G 0 -non_shared -Xcpluscomm
-Wab,-r4300_mul`, no profile change. The saved best (m2c's draft) stood at 11974 after 244 attempts, and the notes asked for a
rewrite of the whole control flow.

The source change, and the measured result before and after (scores, `fast_judge.py`, then the app's `compile_and_diff`):

A rewrite from the target with four record types (the two frame records as the callees fill them, the wave tables, the state)
was 1125 at its first compile, register rows only. One edit was left: `lo + hi` as `hi + lo` in
`*dst++ = ((src[1] << 8) & 0xFF00) + (src[0] & 0xFF);` (0).

The same match from m2c's draft, each step a decomp-repair rule (#4622) unless named otherwise, measured in this order:

| Step | Score |
| --- | --- |
| draft | 12054 |
| `s32 sp65;` read with `lbu 0x65($sp)` as `u8` (`frame_scalar_load_width`) | 10445 |
| `n = X - 1; if (X != 0) { loop: ..; n -= 1; } if (n != 0) goto loop` as `n = X; while (n--)` | 8583 |
| the goto scan over a halfword counter as a `for` with `break` | 8196 |
| `while ((t = v) < 0x10)` loops as `for (v = 0; v < 0x10; v++)` | 6631 |
| the labelled outer block as a `for` | 6241 |
| `*(s32 *)(p + (i * 2))` stored to a halfword as an `s16` element | 6033 |
| `*d = v; d += 1;` as `*d++ = v;` | 6004 |
| a word store moved below the two byte stores the target makes first | 5139 |
| byte sums as rows and elements of member arrays | 3871 |
| count and advance set after the two cursors | 2492 |
| `s32 sp28 = 0;` that is always set first, without the zero | 2345 |
| m2c's `_a1` locals merged, inner locals declared at the top (by hand) | 1846 |
| existing families: operand orders, compound assignments, one statement slide | 76 |
| `ido_sp_declaration_order` with `addressed_frame_record` (253 after the first alone) | 4 |
| `sp38 = E; sp34 = E;` the other way round, twice | 0 |

- **A narrow load of a frame slot m2c declares as a word is a record member a callee fills**, and gives its type. As a word it
  can't stand at an odd offset, so the record repair declines until the width is right.
- **m2c loses the old value of `while (n--)`.** The target copies the count to `$s0`, decrements, and tests `$s0`; the draft tests the
  decremented count and runs one pass less. The `or $s0, $tN, $zero; addiu $tM, $tN, -1` pair is the evidence.
- A `nop` after each load says `-mips1`, whatever the draft's header comment says (it was drafted under `-mips2`).

Failed experiments that would otherwise be repeated:

- The byte sum's other spellings: `(hi & 0xFF) << 8` 1320, a `(u8)` cast on the low byte 2950, `(s16)` casts on both 3210;
  `* 256` for `<< 8`, and the masks on the left, compile the same (1125).
- Moving the word store below the byte stores in all four arms: 7871. Only the last arm has that order.
- Sorting the frame's declarations before the record's members are members: worse (76 -> 253).

What is controlled evidence and what is one function:

The table is one function, each row measured by the isolated judge. Why IDO's temporaries follow these spellings is inferred
from the compiled output, not read in the compiler.
