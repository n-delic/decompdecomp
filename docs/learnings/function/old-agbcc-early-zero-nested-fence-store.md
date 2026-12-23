---
title: A final zero store whose zero is loaded early into a saved register (old_agbcc)
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags: a 58-instruction GBA object setup
(old_agbcc `-mthumb-interwork -O2`): a handle resolved through two globals, a call returning a child record, two
halfword members copied into it (`ldrh r1; movs r5, #0; strh r1`), a flag byte ORed, a second call, and `str r5` of
the zero at the very end. The target keeps the parameter in r4, the zero in r5 and the handle in r6.

The source change, and the measured result before and after (scores, the judge used): with the handle resolved through
pointer locals to the two globals and the dead `& 0x10000` test (65 in the app's judge; 13 register rows), the zero had
to be a local set between a u16 copy of the first halfword and its store, inside three nested `do {} while (0)`, with
a dead bit-16 test of that u16 after it, and the final store nested the same way: 0, accepted by the app.
Why: a plain `p->x = 0;` or `z = 0; ... p->x = z;` gives a zero used in one basic block, which local-alloc takes first
(it gets r4, so the parameter gets r5); a zero that spans blocks is moved down to its use by `update_equiv_regs`
(local-alloc.c) unless it is in a loop, whose notes `do {} while (0)` leaves (read in the compiler source; the
allocation priority part is inferred from the scores).
decomp-repair rule `thumb_early_zero_nested_fence_store` (PR 5031) makes the edit.

Failed experiments that would otherwise be repeated: the zero local set before the load or after the store, `u8`/`u16`/
`u64` zero locals, inline helpers with a zero argument, copies of the parameter, `arg0 = 0;` at the end, a plain
`do {} while (0)` around the whole tail; nesting depths (set, store) (1..2, 1..3) stayed at 35.

What is controlled evidence and what is one function: the scores are controlled; one function. The nested blocks and
dead tests are scaffolding, not the game's C.
