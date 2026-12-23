---
title: A staged handle resolve with the slot and base registers swapped wants the base read without its one-shot loop
kind: finding
compiler: old_agbcc -mthumb-interwork -O2
evidence: observation
date: 2026-12-23
---

A GBA object reset (68 instructions, `old_agbcc -mthumb-interwork -O2`): m2c's draft resolves a heap handle from a
fixed slot inside a `do { }` that wraps most of the body. Saved best 435.

Staged slot and base addresses with `do { handle_base = *base_slot; } while (0);` and the dead bit 16 test (what
`thumb_handle_resolve_draft_staged` writes): 25, only the slot in `r1` and the base in `r0` where the target has them
the other way round. The same without the one-shot loop (`handle_base = *base_slot;`): 0 (app judge).

Also: the rule's optional `do {` before the slot load was consumed without its `} while (0);` when the wrapper covered
more than that statement, so its child did not compile and nothing scored. It keeps such a wrapper now, and takes the
unfenced read as a second step (decomp-repair #4895). `prove_chain.py --families all` on the saved best had stopped
at 435 (829 children).

Failed: the fence-free `u16 *` and `u32` handle spellings without the bit 16 test stay at 10, with the offset loaded
into `r0` instead of the handle's register.

One function; the rule change was checked with `decomprepair run` and the judge, not compiled.
