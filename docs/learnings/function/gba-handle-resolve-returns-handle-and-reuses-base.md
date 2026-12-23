---
title: A handle-resolve setter returns the call's handle, and its store constant reuses the base variable
kind: function
compiler: old_agbcc -mthumb-interwork -O1
evidence: observation
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

A 20-instruction GBA function (`old_agbcc -mthumb-interwork -O1`, the game's other functions use `-O2`): it stores -1
through its argument, calls an allocator that returns a handle, rebases the handle by the word at `0x03000000` when not
null, and writes `0xFF` at `+2`. The epilogue is `pop {r1}; bx r1` (a value is returned), the constant sits in `r2`
and both the base's address and its value are in `r2`. The saved best (240 at `-O2`, 50 at `-O1`) was a `void` draft
with a `resolve_entry(&slot, &D_03000000)` helper.

The source change, and the measured result before and after (scores, the judge used):

Three edits, all needed (the app's judge, `-O1`, byte-identical at 0):
1. In the inline helper, one local is the address and then the value: `u32 base = (u32)&D_03000000; ...
   base = *(u32 *)base;`, with no address parameter (alone: 50 -> 20).
2. The store moves into the helper and takes its constant through the same local: `base = 0xFF; rec->m2 = base;`
   (the movs then lands in `r2`, not `r0`).
3. The function returns the handle the call gave (`return h;`, pointer type). Returning it alone scores 575: the local
   constant takes `r0` in local-alloc, before the global handle can.

With 2 and 3 but no 1: 575 to 590. With 1 alone or with one of 2 and 3: 20 to 590. Under `-O2` the same source is at 10
(with a `& 0x10000` fence) because cse keeps the handle in `r0` for the null test.

Failed experiments that would otherwise be repeated:

A `void` function (ends `pop {r0}`), a non-void one with no `return` (constant in `r0`), returning the handle without
the shared constant, the address as an anchor parameter (`base = (u32)anchor; base = *(u32 *)base;`: 60), newer
`agbcc` (only the order of the copy and the literal load differed, 60), 160 flag variants, and every family of
`prove_chain.py --families all` from the saved best and from the score-10 sources (`nullable_offset_resolve` took 20
to 10, nothing further).

What is controlled evidence and what is one function:

One function. The register explanation (local-alloc takes `r0` for the block's constant before global-alloc colours
the returned handle) is from the `-dl -dg` dumps.

Repair request on the machine's list: 1797996956-d796.
