---
title: A call argument's element member address read through a block-local element pointer (KMC GCC 2.7.2)
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-23
---

A 167-instruction N64 effect limiter that measures, inside a `for` loop, the distance between a slot's object and each
player's object: `d = distSqVec2(&slot->object->pos, &effectSlots[ids[j]].object->pos);`, written as a typed rewrite.
Under `-O2 -g` it judged 60 (app judge): the target materializes the table base (`lui $a2; addiu $a2`) before the
other argument's `lw $a0, 0x50($s0)`, ours after it.

The address taken into a pointer local first (`other = effectSlots + ids[j];`, or the block form
`{ __typeof__(&effectSlots[0]) elem = &effectSlots[ids[j]]; ... &elem->object->pos ... }`) judges 0. Without `-g` the
same source without the local judged 1015, and 455 with `-g`.

Failed spellings (all 60): `&(effectSlots + ids[j])->object->pos`, `&(&effectSlots[ids[j]])->object->pos`, a cast on
the base, the index first, the call split over two lines.

Evidence: one function; the decomp-repair rule `call_element_address_block_local` emits the block form.
