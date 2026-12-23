---
title: GBA: a counter increment split around a constant store (old_agbcc)
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-23
---

A 38-instruction leaf in a GBA game that sets an object's animation and state, bumps a counter and installs a handler,
`old_agbcc -mthumb-interwork -O2`. The object pointer is kept in `ip` because `r3` holds a pointer to a two-byte record
loaded first and `r0` to `r2` are busy.

Measured with the app's judge. The autopilot's best (680) had `t = x + 1; y = 19; x = t;` with the first statement in a
`do {} while (0)`. Writing `{ s32 v = 19; y = v; } x++;` there gives 0. The constant local alone scores 820 and `x++`
alone gains nothing. A typed rewrite from the assembly (a record pointer local `p = &D;` first, `static inline`
animation and state setters) is exact too: without the state setter 1260, without the pointer local 1220.

Failed: `prove_chain --families all` judged 563 children of the 680 source and none improved. The same typed source
under `agbcc` scores 60.

One function. The rewrite is decomp-repair `rules/increment_temp_constant_store.json` (decomp-repair #4969), checked on
this function only.
