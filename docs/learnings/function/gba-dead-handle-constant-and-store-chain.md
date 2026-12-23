---
title: GBA object callback, resolved pointer in ip, a constant through the dead handle and a chained byte store
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-23
---

A 136-instruction GBA object callback resolves a `u16` handle once and keeps the object in `ip` for the whole body
(`mov r0, ip` before every use), with `movs r1, #0x14` straight after the `mov ip, r1`.

The source change, judged by the app (`judge-worker`), on typed C with a `u32 o` handle, a separate `Obj *partner =
(Obj *)o` and the dead bit-16 test:

- Without a second use of `o`, cse replaces `partner` by `o`, the resolved pointer takes a low register and the
  parameter goes to `ip` (2925).
- `o = 0x14; obj->timer = o;` right after the copy (the dead handle carries the next constant): 25.
- `partner->group = obj->group = g[1];` for two separate stores of `g[1]`: 25 -> 0. The array pointer and the mode
  parameter had swapped r2 and r5.

The calls through `partner->cb(partner)` are the `_call_via_r1` thunk. Repairs: `thumb_dead_handle_carries_value`
(third site) and `thumb_same_member_store_pair_chain` (decomp-repair #5155). The dead test and the `do { } while (0)`
around the base read are scaffolding.

Failed: the resolve in a `static inline` helper, `if`/`else` copies to `partner`, `partner` initialised to 0, fences
after the copy (all leave `partner` replaced by the handle). One function.
