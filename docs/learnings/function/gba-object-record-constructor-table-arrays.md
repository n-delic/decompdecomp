---
title: GBA constructor over constant-address record tables wants extern record arrays and a counter stepped from the stored field
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags: a 112-instruction GBA object constructor
(`old_agbcc -mthumb-interwork -O2`): a per-type table (12-byte records) and a per-class table (28-byte records) at
fixed ROM addresses, a DmaFill16 of the new record, a `u16` slot counter, and calls through both tables. The target
forms related addresses from one base (`adds r1, #8`, `adds r0, r6, #4`, `adds r6, #0x10`).

The source change, and the measured result before and after (scores, the judge used): the m2c draft was 3730 (app
judge). A typed rewrite with cast-literal tables was 3365; declaring both tables and the object list as
`extern` record arrays (named by address), passing the class id (not the parameter) to the allocator, `obj->slot = G;
G = obj->slot + 1;` and reading the source byte before the record pointer for two stores gave 0. Reverting one edit
from the match: tables as cast literals 3075-3365, `obj->sprite->a = src->b;` twice 1885 (`staged_store_rise` finds
it, 230), `G++` after the store 240 (rule `stored_counter_step_from_copy`).

Failed experiments that would otherwise be repeated: `obj->slot = G++;` (225), a `classes` local holding the cast
table address (645 at best with the remaining edits wrong).

What is controlled evidence and what is one function: one function; the single reverts were judged one at a time.
