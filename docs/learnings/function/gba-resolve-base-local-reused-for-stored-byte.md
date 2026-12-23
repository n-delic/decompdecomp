---
title: old_agbcc: a byte stored into a resolved handle goes through the resolve's base local
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-23
---

A 104-instruction GBA object state (a six-way `switch` that spawns an object, then two flag ORs around a zero
store), `old_agbcc -mthumb-interwork -O2`, never attempted before. One arm resolves the spawn's returned handle and
copies a byte of the parameter into the record: the target is `bl; ldr r1, =BASE; ldr r1, [r1]; cmp r0, #0; beq;
ldrh r0, [r0]; adds r0, r0, r1; ldrb r1, [r4, #5]; strb r1, [r0, #5]`.

A typed rewrite from the listing scored 225 at once. Every written-out, helper, macro, ternary and temporary spelling
of the store gave `adds r2, r0, #0` (or `r1`) after the call: the loaded byte is a pseudo local to the join block,
local-alloc gives it `r0` first, so the handle (a global pseudo) conflicts with `r0` and needs the copy.

The source that matches writes the byte through the base local:

```c
b = D_BASE;
e = (u32) t;
if (e) {
    e = *(u16 *) e;
    if (e & 0x10000) b = 0;
    e += b;
}
b = arg0->m5;
((Obj *) e)->m5 = b;
```

`b` lives across blocks, so it is allocated by global-alloc after the handle: the handle takes `r0` and `b` takes `r1`.

Measured with the judge: without both edits 225; reusing the base alone 20; the dead bit 16 test alone 225; both 0.
decomp-repair rule `thumb_resolve_base_local_reused_for_byte` (RetroReversing/decomp-repair#4955) makes the pair from
the `M2C_FIELD` byte-copy spelling.

The same effect from a use inside a dead branch (`if (e & 0x10000) b = v;`) scored 30: the value becomes global but
also live across the call. That edit reads an unset variable and was not submitted.

A case listing whose code is all `.byte` (after a jump table) hides its instructions from rules gated on them
(`ldrh` here), so `thumb_handle_resolve_bit16_zero_base` did not run on it.

One function; the rule is controlled only on this shape.
