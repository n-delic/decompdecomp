---
title: the element address found first takes the second register (KMC GCC 2.7.2 -g loop induction variables)
kind: finding
compiler: gcc-2.7.2-kmc -O2 -g
evidence: controlled
date: 2026-12-23
---

One N64 loop over three elements (`-G0 -mips3 -mgp32 -mfp32 -O2 -g`) walks two induction variables made from one
record pointer: the 2-byte members' and a 12-byte member array's. Every instruction was right but the two registers
were exchanged (`$a0`/`$a1`), 80 on the app's judge.

Storing the run of members through a view moved on by whole elements, set before the statements that compute the
values, made it exact (80 -> 0):

    s = (Spinner *) ((Vec3f *) spinner + i);
    x = ...; y = ...; z = ...;
    s->pos[0].x = x; s->pos[0].y = y; s->pos[0].z = z;

The `.loop` dump shows why: strength reduction handles the address givs newest first, and the pointer whose initialising
copy is last takes the incoming argument register.

Failed: `Vec3f *pos = &spinner->pos[i]` with `pos->x` (offsets change, 2050); the view set at the loop's top (25);
reordering the value and store statements (80 at best).

The same function needed `(-p->angle[i] + 0x4000) >> 4`, not `(0x4000 - p->angle[i]) >> 4` (410 -> 0): the former is
`negu; addiu`, the latter loads the constant into a register and `subu`s. The library's rules
`member_run_element_record_view` and `constant_minus_element_negated_add` write both.
