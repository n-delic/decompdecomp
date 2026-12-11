---
title: Duplicate a nested shared arm and stage the guarded selector
kind: finding
compiler: SN64 GCC 2.7.2 (sn-n64-272-0001) -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-11
---

A 309-instruction N64 animation update selects one frame mode, then updates
two subfields of a packed flag byte. The decompiler gave two mode arms one
shared random update. The target also keeps the two boolean predicates in
scratch registers before committing their bitwise AND to the selector.

Correcting a 36-byte record's address and applying existing field read,
pointer update and variable reuse repairs took the app's score from 3245
to 965. The remaining branch mismatch was the shared random update.
Writing the update in both positive else-if arms, with the other case in
the final else, took it to 105. GCC emitted one call by cross-jumping the
identical tails. The Rust `shared_arm_duplicate` extension replayed this
965-to-105 edit from the same starting C.

Reordering the packed-field shifts, using an integer address local for the
record and staging the first comparison address took the score to 30.
There were two complementary 30-point forms. One had identical comparison
destinations but gave both branch guards the selector's saved register.
The other gave the guards scratch registers but wrote the first comparison
directly to the selector's saved register. The compiler's RTL shows the
first comparison being expanded into that destination before allocation.

Starting from the second form, the two equivalent guard shapes
changed as follows. Here `mode_matches` stands for the existing other
boolean expression.

```c
if (guard != 0) {
    guard ^= 1;
    selector = mode_matches & (guard == 0);
}
```

```c
if (guard != 0) {
    selector = guard;
    selector = mode_matches & (selector == 1);
}
```

This scored 0 and the app independently recorded a byte-identical match.
Narrowing both locals to `u16` also scored 0 in an isolated probe. The
`guarded_boolean_selector` family emits the copy variant. The matched C
retains unused declarations from the search and uses a 32-bit integer
local for the record address. The function's compiler profile stayed the
same.

Branch, mask, equality and explicit compare-address grids covered the
alternative spellings. Holding the equality until before the guard,
commuting the raw address expression, and using lower-width boolean
temporaries individually did not close the final rows.

The before/after scores above are isolated measurements on one function
and the final recorded app verdict. The Rust unit tests cover the
transforms and cases where other uses of the shared label or guard make
them unsafe to apply.
