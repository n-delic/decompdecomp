---
title: A dead bit-16 test can assign the reloc base instead of the handle to swap two saved registers (old_agbcc -O2)
kind: finding
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-23
---

A 170-instruction GBA state function resolved a handle in place with the usual never-true test:

    if (h != 0) {
        h = (Obj *)(u32)*(u16 *)h;
        if ((u32)h & 0x10000) h = 0;     /* score 55: handle in r6, a flags variable in r7 */
        h = (Obj *)((u8 *)h + base);
    }

Writing `if ((u32)h & 0x10000) base = 0;` matched exactly (score 0). The test is never true, so the program is the
same. The `.greg` dump shows why: the handle pseudo was allocated before a loaded table address and took `r6` first.
With one reference fewer in the handle pseudo the table address goes first, and the handle gets `r7`.

Keeping the dead test at all matters: without it `ldrh` goes to a scratch register (`ldrh r1, [r7]`) instead of back
into the handle's (`ldrh r7, [r7]`), which scored 10 to 25.

One function; the rule "which pseudo's reference count the dead body changes" is what to try on another one, not a
claim that it always swaps.
