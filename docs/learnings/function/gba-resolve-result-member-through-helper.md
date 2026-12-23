---
title: A handle resolve's byte update written through the helper's result
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-23
---

An 80-instruction GBA object spawn state, `old_agbcc -mthumb-interwork -O2`: a `switch` on a state word picks a kind
and three `u16` coordinates, a call returns a handle, and `0x28` of the resolved record gets `|= 8`. The target
resolves with `bl; ldr r1, =BASE; ldr r1, [r1]; cmp r0, #0; beq; ldrh r0, [r0]; adds r0, r0, r1`, then `adds r0, #0x28`.

The saved best (655) stored the resolve's result back into its local and updated the byte through `M2C_FIELD`.
Measured with the standalone judge (fast_judge.py), from the saved best:

| edit | score |
| --- | --- |
| member access through the result alone, result stored back | 1325 |
| dead `if (p & 0x10000)` test in the resolve helper alone | 655 |
| result not stored back, `M2C_FIELD` kept | 730 |
| result not stored back, one member update through the helper's result | 10 |
| the same plus the dead bit 16 test | 0 |

So the source is `((Obj *) resolve(&handle, &base))->flags |= 8;` with the dead test inside the helper
(docs/learnings/function/agbcc-doubled-handle-test-dead-bit16.md is a sibling behaviour).

Repairs: decomp-repair rule `thumb_resolve_result_member_direct` (655 -> 10), then `thumb_handle_resolve_bit16_guard`
(10 -> 0). `prove_chain.py --families all` found nothing from the saved best before the new rule.

One function; the rule is controlled only in that the judge accepted the chain's output.
