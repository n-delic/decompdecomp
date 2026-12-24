---
title: old agbcc prints its global allocation order, and a one-shot scope on a constant's use can move it
kind: finding
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-24
---

What the function (or case) looked like and the exact compiler and flags:

A 222-instruction GBA object update (a `u32` handle resolve, one-bit fields, no loop) whose typed C differed only in
which saved register (`r5`, `r6`, `r7`) held three values. old_agbcc -mthumb-interwork -O2. `passes.py` and
`compiler_passes` refuse old_agbcc, but the binary itself takes `-da`/`-dg`: run it on a preprocessed copy
(`old_agbcc c.i -o c.s -mthumb-interwork -O2 -dg`) and read `c.i.greg`. "N regs to allocate: ..." is the allocation
order, "Register N, refs = R, live_length = L" the inputs; priority is `floor_log2(R) * R / L`. Each enclosing
`do { } while (0)` adds to the refs of the registers its statement names, so the order can be read and aimed at
instead of guessed.

The source change, and the measured result before and after (scores, the judge used):

185 (register rows only) to 0 in the app judge, only together: scopes two deep round `out = 0;`, `out = -1;`, a
pointer copy and `p->anim->flags2 &= 0xF7;`, one round the first arm's `= out` stores and one round a later member
store. The scope on `&= 0xF7` names no local: it raises the hoisted constant `0xF7`, so that it takes `r4` before the
pointer copy does, which then gets `r5`.

Failed experiments that would otherwise be repeated:

Spellings of the handle resolve alone (a helper taking the slot, `vu16`, a separate value variable) either keep the
value in a temporary (`ldrh r1, [r7]; adds r7, r1, r0`) or give the pointer too many refs and it takes `r5`.
Single library families reach 90 at best (`run_weight_scope`).

What is controlled evidence and what is one function:

One function for the exact edit list. The dump reading applies to any old_agbcc function.
