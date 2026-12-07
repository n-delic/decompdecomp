---
title: ido stack record declaration sites
kind: finding
compiler: ido-5.3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: observation
date: 2026-12-05
---

An N64 caller stored a word, pointer and three byte fields into separate `spNN`
locals and passed the word's address to a callee. The callee reads offsets 0, 4,
and 8: these are one argument record, not independent dead stores.

With the compiler and flags above, the saved C scored 4: all four differences
were stack offsets. Recovering a contiguous struct at the end of the initial
local declarations scored 6. Putting that same struct first or after any of the
first three register locals also scored 6. Putting it after the fourth register
local, before the second loop's two register locals, scored 0. The running app's
ordinary compile-and-diff judge confirmed linked byte equality for all 279
instructions, and its subsequent summary recorded matched with score 0.

The exact source change was to replace five adjacent scalar declarations with
one struct containing the same fields in ascending recovered offset order,
rewrite their uses as member accesses, and move that declaration between the
two register-local groups. No padding variables or compiler-setting changes
were used. The standalone judge reproduced the same scores.

The existing stack-argument-record repair only inserted its record first.
A combined repair must also offer insertion sites between initial uninitialized
local declarations; a greedy chain cannot see this improvement because record
recovery by itself regresses 4 to 6.

Splitting either 64-bit time expression into an explicit local did not help:
the measured variants scored 18, 30, 623, 627 or 641. A bounded 400-child existing
repair chain stayed at 4. The floating-register-profile flip does not compile
with this IDO profile.

This is controlled before/after evidence on one real function, not a compiler
source explanation. The reason declaration placement changes IDO's stack object
placement remains a hypothesis. A full rebuilt image was not checked.
