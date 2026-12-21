---
title: IDO -O1 ends the basic block at a block that declares a variable, so a display-list macro is a scheduling fence
kind: finding
compiler: ido-7.1 and ido-5.3 -g3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: controlled
date: 2026-12-21
families: ido_packet_declared_scope, m2c_field_record_view
---

## What the function looked like and the exact compiler and flags

Five colour setters of an N64 racing game (59 to 70 instructions, `-g3 -O1 -mips1`, the same result under ido-7.1 and
5.3). Each reads a cursor through a parameter, writes one 0xFA (SetPrimColor) packet, sets a few globals and writes the
cursor back. In the target the packet's copy of the cursor is stored to its stack slot and read back, and no
instruction of the packet mixes with the ones around it. m2c writes function-level copies:

```c
temp_t1 = spC;
sp4 = temp_t1;
spC = temp_t1 + 8;
*sp4 = 0xFA000000;
M2C_FIELD(temp_t1, s32 *, 4) = colour;
```

## The source change, and the measured result before and after

The packet is a Gbi macro on `gfx++`: a block with its own cursor.

```c
{ GfxW *_g = gfx++; _g->w0 = 0xFA000000; _g->w1 = colour; }
```

With the fields as record members (`arg1->m1A`, `&arg2->mC[arg1->m4]`) all five are exact (saved bests were 2965 to
4410). From the untouched m2c draft the rule `ido_packet_declared_scope` alone gives 2365 -> 75, 2525 -> 75, 2520 -> 70
and 2520 -> 70, and `m2c_field_record_view` on that gives 0; the fifth (695 -> 500) also needs its narrow temporary folded.

What makes the boundary, one change at a time on one of them:

| the packet written as | score |
|---|---|
| statements in the function's body | 1150 |
| the same in plain braces `{ .. }` | 1150 |
| in braces with the cursor declared there | 20 |
| in braces with any declaration (`s32 unused;`) | 20 |
| a label before and after it (`fence0:;`) | 20 |
| the exact source, the cursor declared at function level | 1130 |

Putting the block on one line or on several does not matter.

The last 20 were `M2C_FIELD` casts: the same load through a record member takes the other place in an `|` or `+`
(`or $t7, $t8, $t0` against `or $t7, $t0, $t8`). A draft whose operands were swapped by hand to make up for the casts
gets worse with members (20 -> 70), so write the members first and commute afterwards.

## What to try next time (and what did not work)

- `label:;` lines that a search left around a two-word store in an IDO `-O1` match stand for such a block.
- Operand-order rows left in a draft with `M2C_FIELD`: make every field a member before trying any order.
- `gbi_block_cursor` and `gfx_packet_postinc_cursor` had no child on these drafts (no `Gfx *` cursor, two copies).
- That it is the declaration's debug or scope record that ends the block is a hypothesis: IDO's source is not at hand.
