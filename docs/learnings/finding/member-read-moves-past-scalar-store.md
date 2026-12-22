---
title: a struct member read moves past a scalar global's store, a cast read does not
kind: finding
compiler: KMC GCC 2.7.2 -O2 -g
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 58-instruction object-to-cell relinker: three floats copied from the object into globals, then a call whose first
argument is a word member of the object (`lw $a0, 0x14($s2)` above the `lwc1` and `swc1` of the third float), then a
`for` over a table of records. `-G0 -mips3 -mgp32 -mfp32 -O2 -g`, as the neighbours were built.

The source change, and the measured result before and after (scores, the judge used):

The m2c draft read the word as `*(s32 *)((s8 *)arg0 + 0x14)`. The scheduler keeps such a read below the store to the
third float's global. Read as a struct member (`((Obj *) arg0)->cell`), with the two neighbouring float globals as one
record (`D.x`, `D.y`), it moves above the store. With a `for` loop and an unused `volatile u64` pad removed: app judge
395 -> 0. From the draft the library reaches it in two steps, `field_struct_view` (395 -> 80) then
`balanced_call_references` (80 -> 0); under plain `-O2` the typed source scored 660.

Failed experiments that would otherwise be repeated:

Dropping the two float temporaries changed nothing. The member read without the record globals stayed at 85.
`prove_chain --families all` took `balanced_call_references` first (395 -> 180) and hit its cap before finding the
second step: name the two families.

What is controlled evidence and what is one function:

One function. The ablations (record globals and member read, each removed) were judged on it.
