---
title: A Thumb rebase-if-not-null that loads both addresses first, and the halfword it adds in place
kind: finding
compiler: old_agbcc -mthumb-interwork -O2 and -O1
evidence: verified
date: 2026-12-05
---

What the function (or case) looked like and the exact compiler and flags:

A family of small callers in a GBA game (`old_agbcc -mthumb-interwork`) reads a table pointer and a base word from
work RAM and rebases the pointer only when it is not null: `ldr r1, =table; ldr r0, =base; ldr rX, [r1]; ldr r0, [r0];
cmp rX, #0; beq; ldrh rX, [rX]; adds rX, rX, r0`. Machine drafts scored 225 to 605.

The source change, and the measured result before and after (scores, the judge used):

- A `static inline` helper taking the two values (`return p ? (u16 *)(*p + base) : p;`) reaches 20: combine moves the
  table's load into the copy of the parameter, so the base is read first.
- A helper taking the two addresses, with the base read inside `do { base = *anchor; } while (0);`, reaches 10 under
  `-O2`: the loop weight raises the base address's local-alloc priority, so the table address takes `r1` and both
  addresses are loaded before either value. Under `-O1` the same helper is exact for the callers whose address range
  is built with `-O1`.
- The last two rows under `-O2` are `ldrh r1, [rX]; adds rX, r1, r0`. With `-fexpensive-optimizations` combine folds
  the `zero_extend` of the halfword into the add (a paradoxical subreg of the memory), and reload takes another
  register when the destination is the address register. Reading the halfword into the pointer and putting a test no
  `u16` can pass (`if ((u32)p & 0x10000) p = 0;`, or `base = 0;`) before the add leaves the load as its own
  instruction: the two are in different blocks when combine's links are built, and combine then removes the test from
  the bits it knows are clear. Exact on the strict judge. The test is a fence, not the game's own C.

Failed experiments that would otherwise be repeated:

Several thousand compiles of value helpers (parameter order, ternary and `if` bodies, volatile reads, dead
initialisers, struct and array spellings of the two globals) never gave both the load order and the add. A test
combine cannot fold (`v != 0xFFFFFFFF`) leaves a compare behind.

What is controlled evidence and what is one function:

The load order and the fence are each measured on more than ten callers of one game, all with a `u16` offset.
A signed halfword can set the tested bit, so the fence is not offered for it. The repair family is
`nullable_offset_resolve` in decomp-repair.
