---
title: two copies of a pointer parameter and a volatile cursor for two I/O register stores
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags: a 48-instruction GBA state handler
(`old_agbcc -mthumb-interwork -O2`). The prologue copies the pointer parameter twice (`adds r2, r0, #0; adds r3, r2, #0`),
and the two stores to the display registers load one base once, then `adds r1, #4`.

The source change, and the measured result before and after (scores, the app's judge): the saved best stored a
function's value instead of its address and scored 575.
- `&sub_X` for the bare `sub_X` store: 725 (worse alone, so a greedy search never takes it).
- A second name for the parameter at the first read and another at the last write (`void *a = arg0, *b = arg0;`): 60.
- One `volatile` block-local pointer for the two I/O stores, stepped between them: 0.
A typed rewrite with `Obj *p = arg0;` used everywhere and a `volatile u16 *reg` was also exact.
Rules `thumb_param_first_read_last_write_copies` and `io_register_pair_volatile_cursor` (decomp-repair) do it.

Failed experiments that would otherwise be repeated: one single-use copy (`parameter_second_copy`) changed nothing;
`volatile` casts on the two constant stores changed nothing; a non-volatile cursor scored 350 and two indexed stores
through an array 2005; `prove_chain --families all` found no child from either the saved best or its `&` fix.

What is controlled evidence and what is one function: one function.
