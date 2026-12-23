---
title: old_agbcc: a u8 member used as an index stays a u8 local; an s32 local costs a saved register
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

A GBA game, a 52-instruction spawn routine under `old_agbcc -mthumb-interwork -O2`: it reads a byte id from an entry
struct, skips on 0xFF, clears a record in an array, calls an optional per-type handler from two ROM tables, then calls
a helper with the id. The app's saved best (an m2c draft) stood at 1135.

The source change, and the measured result before and after (scores, the judge used):

A typed rewrite: tables as extern record arrays at the literal-pool address with member offsets, the call through the
`_call_via_r2` thunk written as an indirect call. With `s32 id = e->id;` it scored 975. `u8 id` alone 605; the table
index `type = tableA[e->kind].type;` in its own local before the second table (then `tableB[type].fn`) alone 560; both
together 0 (the app's judge). The target's `adds r6, r1, #0` copy is the u8 local.

Failed experiments that would otherwise be repeated:

`prove_chain.py --families all` from the saved draft found no child better than 1135. From the typed source with the
`s32` local it reached 255 (temporary_hoist first) and stopped; `member_width_local` returns no child for a local
declared with an initializer (request 1798023294-69c4).

What is controlled evidence and what is one function: one function; each score measured with the app's judge.
