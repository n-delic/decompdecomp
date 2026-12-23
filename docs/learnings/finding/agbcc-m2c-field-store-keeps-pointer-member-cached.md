---
title: old_agbcc keeps a pointer member cached across an M2C_FIELD halfword store, but reloads it after a record member store
kind: finding
compiler: old_agbcc -mthumb-interwork -O2
evidence: observation
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags: a GBA setup function (`old_agbcc
-mthumb-interwork -O2`) reaching one object through a pointer member of a fixed-address record. The target reloads the
pointer before each of two halfword stores (`ldr r2, [r4, #0x18]` twice). m2c's `M2C_FIELD(rec->m18, s16 *, 0x1C) = 0x50;
M2C_FIELD(rec->m18, s16 *, 0x1E) = 0x40;` compiles to one load.

The source change, and the measured result before and after (scores, the judge used): all accesses typed as members of
one record behind the pointer (`((struct G *)0x03003E30)->m18->m1C = 0x50;`, the byte `|=` chains too), after the rule
`literal_and_address_locals_before_stores`: 235 -> 0 in the app's judge.

Failed experiments that would otherwise be repeated: only the byte `|=` chains typed, with the two `M2C_FIELD` halfword
stores kept: 1050. The `extern` symbol in place of the fixed address makes no difference (0 either way).

What is controlled evidence and what is one function: one function.
