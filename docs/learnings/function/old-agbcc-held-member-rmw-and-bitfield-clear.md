---
title: A held member pointer for a read-modify-write and a -5 byte clear as a bit-field (old_agbcc, GBA)
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: observation
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

A 48-instruction GBA object initialiser, `old_agbcc -mthumb-interwork -O2`. m2c's draft (saved best, 350) stored
four fields through `t = o->m;`, then cleared a bit of a fifth with `((T *) (o->m))->f = 0xF7 & ((T *) (o->m))->f;`
(an extra `ldr` of `o->m` after the byte stores) and cleared bit 2 of another byte with `(u8) (-5 & x)`, which GCC
folds to `movs r0, #0xfb` where the target has `movs r0, #5; negs r0, r0`.

The source change, and the measured result before and after (scores, the judge used):

The read-modify-write takes the local `t` (alone 350 -> 390), and the `-5` clear is a bit-field store, offered by
`byte_mask_bitfield` (alone 640). Together: 0, byte-identical in the app's judge. The first edit is decomp-repair's
rule `held_member_rmw_reread` (#4887); `prove_chain.py --families held_member_rmw_reread,byte_mask_bitfield
--combine 10` reaches 0 in one step.

A from-scratch typed record with `p = o->m;` and a `u8` bit-field at the second byte also matched at once.

Failed experiments that would otherwise be repeated:

Making both `o->m` clears bit-fields builds the wrong constants (`movs r2, #9; negs`): the two `0xF7` masks on
`o->m` are plain `&=` on a `u8`. The families before the rule (943 children) left 350 unimproved.

What is controlled evidence and what is one function:

The scores above are one function.
