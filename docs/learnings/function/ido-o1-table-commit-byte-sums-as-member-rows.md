---
title: IDO -O1 table commit: byte-sum record fields are rows of member arrays, one and two levels (750 -> 0)
kind: function
compiler: ido-5.3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

An N64 puzzle game's 417-instruction routine that ranks a 20-row table (0x18-byte records at 0x1704), copies the ten
best rows into one of seven saved tables (0xF0 bytes each, at 0x1074) and clears the first. The saved best had every
instruction and the frame right, with 150 rows of register differences only: the target loads the structure's pointer
before scaling the index and adds `addu base, product`; ours added `addu product, base`, and every later temporary
moved.

m2c wrote each field as a byte sum, `M2C_FIELD(((D * 0xF0) + arg1 + (i * 0x18)), u8 *, 0x107E)`. The source reads
member arrays of one structure, `board->saved[D][i].a = board->current[order[i]].a;`. The operand order is the rule in
docs/learnings/finding/ido-record-member-address-operand-order.md; this case adds the two-level table.

The source change, and the measured result before and after (the app's judge):

| change on the saved best | score |
| --- | --- |
| the seven copies' destinations only | 945 |
| the seven copies' sources only | 895 |
| one site alone (rule children) | 605 to 895 |
| both sides of the seven copies | 125 |
| and the cleared byte loop's store | 30 |
| and the address passed to a call, `&board->current[slot]` | 0 |

The structure's real layout isn't needed. A padded view per field gives the same code: `((struct { char pad[0x1710];
struct { u8 b[0x18]; } a[1]; } *) arg1)->a[i]`, and for the two-level table `a[1][0xF0 / 0x18]` indexed `[D][i]`.
decomp-repair rule `m2c_field_byte_sum_member_rows` writes every such field in one child (750 -> 30), and
`base_offset_record_address` finishes it (30 -> 0). The plain structure with `for` loops in place of m2c's `do`/`goto`
loops is also exact and is the version recorded; the loops' spelling changes nothing.

Failed experiments that would otherwise be repeated:

- Hoisting `arg1 + D * 0xF0` into a local before the copies: 1915 to 4464, by where it was declared. The original
  recomputes it per statement.
- A local for `order[i]`: 850. A `register u8` for the copied byte: 2022.
- Swapping the declarations of the loop counters: 820 (it moves their frame homes).
- A sweep of every library family on the saved best: nothing below 605 (`commuted_factor`).

What is controlled evidence and what is one function: the table is one function, each row judged alone. That a member
array's base is evaluated before the scaled index is controlled evidence in the finding above.
