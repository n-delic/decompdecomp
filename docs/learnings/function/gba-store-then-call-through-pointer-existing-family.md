---
title: A GBA callback stored and then called, drafted as a call to the thunk's address, and the family list that hid its repair
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: controlled
date: 2026-12-04
---

What the function (or case) looked like and the exact compiler and flags:

A 30-instruction Thumb function of a GBA game, saved at 10. It stores a function's address in a field of the object
and then calls through that field. The only differing rows: the literal-pool load of the address and the store of it
used r0 where the target has r1. The saved C called `sub_ADDRESS(obj)`, and that address is `_call_via_r1`.

The source change, and the measured result before and after (scores, the judge used):

`sub_ADDRESS(obj);` written as `((void (*)(void *)) (obj->callback))(obj);` right after the store: 10 -> 0 in the
isolated judge, then recorded exact by the app. `arm_call_veneer_indirect` (decomprepair 0.6.704) does it by itself:
`prove_chain.py --families arm_call_veneer_indirect` on the saved best reaches 0 in one step. No new family was needed.
The address was just loaded from a literal pool, so the draft assembly keeps the `bl sub_ADDRESS` spelling there
(see "naming the call-through-register thunks") and saved drafts of this shape still need the repair.

Failed experiments that would otherwise be repeated:

`families.py veneer` answered "0 families": it read only the installed library's Python files, so no Rust-only family
(320 family rows, every new one) could be found by searching, and the next step would have been a duplicate. It now
lists them from the library's own registry, with their processors. Passing the stored pointer as a second argument of
`sub_ADDRESS` also scored 0, but it is not what the code does.

What is controlled evidence and what is one function:

One function for the repair. The listing is covered by tests/test_match_skill_families.py.
