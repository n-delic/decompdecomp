---
title: a member increment lets a scalar global load move above its store (GCC 2.7.2)
kind: finding
compiler: gcc-2.7.2-kmc -O2 -g
evidence: observation
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags: an N64 function (110 instructions) that
claims a node and, when no other node shares its owner, points it at a counter slot in a table of records, adds one
to the slot's count and stamps the slot from a scalar global. `-G0 -mips3 -mgp32 -mfp32 -O2 -g`. The target loads
the scalar global before it stores the new count.

The source change, and the measured result before and after (scores, the judge used): after
`node->ref = &table[k].count;`, writing `*node->ref = table[k].count + 1;` kept the global's load after that store
(650, app judge). Writing `table[k].count++;` was exact (0). A store through a plain pointer may alias the scalar
global; a member store at a varying array index does not, so the scheduler moves the load up.

Failed experiments that would otherwise be repeated: `table[k].count += 1;` and
`table[k].count = table[k].count + 1;` both scored 800: each moves the store after a following `= 0` member store.
Only `++` was exact. From the raw machine draft, `deref_member_store`, `word_symbol_byte_offset` and
`run_weight_scope` reached 4160 -> 2630 within prove_chain's cap; from a typed rewrite the library's
`global_read_local_hoist` also reaches 0.

What is controlled evidence and what is one function: one function; not a controlled probe.
