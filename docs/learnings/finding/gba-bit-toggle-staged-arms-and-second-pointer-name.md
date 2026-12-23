---
title: agbcc bit toggle, staged arms and a second pointer name after the join
kind: finding
compiler: old_agbcc -mthumb-interwork -O2
evidence: controlled
date: 2026-12-23
---

A 56-instruction Thumb state setter: field stores, then one flag bit of a byte toggled by an `if`/`else`
(`lsls r0, r1, #0x1c; cmp; bge; movs r0, #9; rsbs; ands r0, r1; b; movs r0, #8; orrs r0, r1; strb r0`), then more
writes through a second copy of the object pointer (`adds r5, r4, #0` in the prologue).

Judged in the app (old_agbcc -mthumb-interwork -O2), from the typed rewrite:

- `ands r0, r1` needs both arms in one `int` local, stored once after the join: `t = -9 & v; ... t = 8 | v; *p = t;`.
  A store in each arm (`*p = -9 & v;`) scores 365; only the first arm staged scores 15.
- `if (...) { x.bit = 0; } else { x.bit = 1; }` on a 1-bit bit-field scores 15: write the byte view.
- The statements after the join use a second name `obj` of the parameter, the last store the parameter: with no
  second name 2075, only the bit store through `obj` 5, only the word store 1660, both 0.
- A nested record pointer read once into a local (`s = p->sub;`) matters too (810 without it).
- The mask of a plain byte member is `s->flags &= 0xF7`; a bit-field store there gives `-9` from the zero register.

Repairs: decomp-repair rule `arm_bit_clear_set_staged_store`; the second pointer name is on the repair list
(`entry_parameter_copy` reaches 130). One function; the toggle rule's before/after is controlled.
