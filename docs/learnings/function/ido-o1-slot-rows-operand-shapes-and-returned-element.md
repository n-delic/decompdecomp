---
title: an IDO -O1 sound slot allocator, five operand shapes that are exact only together, and a returned element address
kind: function
compiler: ido-5.3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

What the function looked like: a 336-instruction N64 sound routine that picks a free slot for each layer of an
instrument and fills one record of a table (0x24 bytes a slot) plus three parallel arrays. The saved best held 1220
under the right profile: one extra `andi` and 130 register rows from there on. Earlier sessions tried the mask alone,
saw it score worse and put it back.

IDO hands out temporaries in rotation, so one wrong operand shape renames every register after it. Five edits of the
m2c spelling, every subset scored by the exact judge (start 1220):

| edits | score |
|---|---|
| mask: `(++n & 0xFF) < 2` on a `u8` counter as `++n < 2` | 1330 |
| product: `((i + (i << 3)) << 2)` as `i * 0x24` | 1380 |
| base: `((i * 4) + p)` as `(p + (i * 4))` | 1380 |
| table: `*(s32 *)(M2C_FIELD(p, s32 *, K) + (i * 4))` as `M2C_FIELD(p, s32 **, K)[i]` | 1405 |
| sum: `table field + record member` with the member first | 810 |
| mask + product + table + sum (the best four) | 280 |
| all five | 0 |

decomp-repair's rule `m2c_slot_rows_ido_operand_shapes` (#4160) writes the five as one child: 1220 -> 0.

The match itself came from a rewrite with typed records and `for` loops, which had none of the five problems and one of
its own. A byte local is stored and tested (`sb $t9; lbu $t3; nop; blez $t3`), and ours tested `$t9` without the
reload, at 1580. No spelling of that loop or its bound moved it (`for`, `while`, `do` under an `if`, casts). The cause
was the `return` above it:

| the first return | score |
|---|---|
| `(u8 *) &p->rows[i]`, `p->rows + i`, `(u8 *) p->rows + i * sizeof(p->rows[0])`, or `&p->rows[i]` with no cast | 1580 |
| `(u8 *) &p->rows[i].first` (the record's first member) | 0 |
| `(u8 *) p + (i * 0x24) + 0x110` | 0 |

The function's last `return` has the same form on another index and makes no difference either way. Why the first one
decides a reload in the next block is not known (no compiler source); that the two addresses reach ugen as different
trees is a hypothesis. Rewriting a returned element address as its first member needs a record's first member name, which
a JSON rule can't read yet: it is on the repair list.

So: when one reload is missing and no spelling of its own block brings it back, vary the statement before the block,
returned addresses included. And test operand-shape edits as a set, not one by one.

One function; both tables are controlled.
