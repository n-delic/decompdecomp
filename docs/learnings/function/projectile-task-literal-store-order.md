---
title: projectile task literal store order
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-07
---

What the function (or case) looked like and the exact compiler and flags:

A 447-instruction N64 projectile task (allocates an object, spawns an effect, then loops forever: bounce, test
four linked actors for an edge hit, update the effect, `waitFrames(1)`), KMC GCC 2.7.2
`-G0 -mips3 -mgp32 -mfp32 -O2 -g`. The saved best was a raw m2c draft at 16106.

The source change, and the measured result before and after (scores, the judge used):

1. Plain C rewrite from the target (app judge, `fast_judge.py`): typed records per pointer family, the linked-actor
   table read as `gLinkedActors[i]` in a `for (i = 1; i < 4; i++)`, callee arguments read from the call sites
   (`getChainLinkValue(&gSpawnRequestList, 0x7D0)`, `initTrackTiming(p, 4096.0f, 1.5707962f, 0x28, 0, 1)` with
   float parameters), and the `sqrt.s` / `c.eq.s` / `jal` fallback written as the `sqrtf` builtin: 16106 -> 4410.
   m2c had misread two things that only the full listing shows: the `gLinkedActors[0]` read after
   `initTrackTiming`, and which field the second difference uses. MCP `get_assembly` pages dropped lines here; read
   the TARGET column of `fast_judge.py --diff --rows all` instead.
2. `%hi/%lo` rows for the globals are display-only: raw-address macros made it worse (7015, the address got CSE'd
   into a register); keep the symbols. 4410 -> 3320 with the a.x / a.y store order and the right field.
3. One sqrt spelling (`k = x*x + z*z; k = sqrtf(k) * 0.25f;` in one of the two copies): 3260; the other 15
   spellings compiled identically.
4. `fx->a8 = 7.68f;` written after `fx->a4 = o->x + 12.8f;` at both sites (the target builds 12.8f's `lui/ori`
   first; the store of the literal still comes first because it has no input latency): 2830. Alone the
   `state = 1;` slide past the next store: 2530. Both: 0.

Failed experiments that would otherwise be repeated:

- Store order from the target's store instructions points the wrong way for both edits above: the literal store
  is issued first although it was written second. The constants' build order is the cue for float literals.
- `prove_chain.py --families all` from 3260 found both moves but greedily took `stored_field_reread` and
  `statement_sink_past_call` first (2725). decomp-repair `float_literal_load_order` now offers the two-site swap
  as one child from the constant order; `store_run_move` offers the state slide.

What is controlled evidence and what is one function:

One function. The constant-order rule is a hypothesis from this function (not read in sched.c).
