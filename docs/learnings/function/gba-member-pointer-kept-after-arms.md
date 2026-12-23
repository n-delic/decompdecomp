---
title: A member pointer stored through in both arms is a local assigned in each arm (old_agbcc)
kind: function
compiler: old_agbcc
evidence: observation
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags: a GBA object's animation restart (56
instructions, ARM/Thumb), `old_agbcc -mthumb-interwork -O2`. An early-return guard calls a function on the object; then
an `if`/`else` writes `obj->sprite->anim` with one of two constants and the code after it writes three more members of
`obj->sprite`.

The source change, and the measured result before and after (scores, the judge used): the saved m2c best scored 450.
Assigning `p = obj->sprite` in each arm and using `p` for the arm's store and the later ones: 440 (the reloads vanish).
Adding a copy of the parameter used only for the guard's call (`o = arg0; f(o);`, the existing family
`param_void_ptr_alias_local`): 0. The copy alone is worse (610), so a greedy chain needs the pointer local first. A
`static inline` setter taking the sprite pointer also gives the single load. Judged by the app (linked bytes verified).

Failed experiments that would otherwise be repeated: every plain `obj->sprite->x` spelling after the join reloads the
pointer; chaining `f68 = f70 = 0` changes nothing.

What is controlled evidence and what is one function: one function. The rule is decomp-repair
`arm_member_pointer_kept_after_arms`.
