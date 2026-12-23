---
title: agbcc handle resolve where the draft copies the heap base into a local first
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: observation
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

A 60-instruction GBA leaf that resolves a heap handle from a fixed slot, clamps a value computed from two
fields and stores two results. old_agbcc -mthumb-interwork -O2. Saved best (m2c draft): 435. m2c wrote the
resolve as `p = *(u16 **)SLOT; if (p != NULL) { v = D; do { p = *p + v; } while (0); }`, the base copied into
a second local that is reused later for the clamp.

The source change, and the measured result before and after (scores, the judge used):

Hold the slot's and base's addresses in locals, read the base in `do { } while (0)` after the handle, load the
offset into the handle's own variable, test its bit 16 (never true) and add the base: 0 with the app's judge.
Keeping `v = base;` before the add is still 0. decomp-repair `thumb_handle_resolve_draft_staged` now has a
second site for this shape (decomp-repair #4879): one child from the saved best, 435 -> 0.

Failed experiments that would otherwise be repeated:

A typed rewrite without the staged locals was 405; with them 120. The bit 16 test without the fence was 90; the
fence without the test (and the generic weighting families) stalled at 10 (the offset loaded into a third
register, `ldrh r1` for `ldrh r3`).

What is controlled evidence and what is one function:

One function. The three parts (address locals, fence, bit 16 test) were shown together in the rule's first site;
this adds only the spelling of the draft it matches.
