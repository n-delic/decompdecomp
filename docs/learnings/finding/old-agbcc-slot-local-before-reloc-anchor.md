---
title: old agbcc: the order of two address literals follows which is put in a variable first
kind: finding
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-23
---

A 94-instruction state-change function resolves two 16-bit handles against a relocation base. Before the change
the only differing rows were two literal-pool loads in the wrong order: the handle slot's address and the base's
address (`ldr r0, =slot` before `ldr r2, =base`), with old_agbcc -mthumb-interwork -O2.

Source change: put the slot address in its own local before the base address is taken, then pass both to the
inline resolve:

```c
u16 **sl = (u16 **)SLOT;
anchor = (u32)&gBase;
p = resolve(sl, (u32 *)anchor);
```

Instead of `resolve((u16 **)SLOT, (u32 *)(anchor = (u32)&gBase))`. Exact judge: 210 before, 0 after.

On the same function, the second resolve loads the halfword into the handle's own register
(`ldrh r4, [r4]`) only with a dead test on it, `e = *(u16 *)e; if (e & 0x10000) e = 0; e += anchor;`; a `volatile`
read, a `do {} while (0)` between the two statements and `(u16)` casts all left a temporary (`ldrh r0, [r4]`).

One function, not a universal rule.
