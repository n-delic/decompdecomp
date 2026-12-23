---
title: a two-destination matrix fill: a plain indexed for loop with chained stores gives the stepped pointers (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-23
---

A 25-instruction leaf that writes a 3x3 identity rotation from a data table into two matrices of a node (at +0 and
+0x30). The target steps three source pointers 0xC apart and one destination pointer, with a counter. KMC GCC 2.7.2,
`-G0 -mips3 -mgp32 -mfp32 -O2` (also exact with `-g`; 2860 at `-O1`).

The source, exact on the first compile (saved m2c draft 1225):

```c
extern f32 sIdentity3x4[][3];
f32 (*d)[3] = arg0;
for (i = 0; i < 3; i++) {
    d[0][i] = d[4][i] = sIdentity3x4[0][i];
    d[1][i] = d[5][i] = sIdentity3x4[1][i];
    d[2][i] = d[6][i] = sIdentity3x4[2][i];
}
```

No hand pointers: strength reduction makes them, and sets them up in the reverse of their first use (`+0x18`, `+0xC`,
the destination, then the table's base). The stores must be chained; two statements per row, each re-reading the table,
scored 790. A rewrite with explicit source pointers scored 1475 to 2105 at `-O2` (155 only under `-O1` with the
scheduling passes turned on).

The library reaches it too: `prove_chain.py --families all` from the saved draft went 1225 -> 450
(`symbol_address_local`) -> 0 (`m2c_refinement`), so no new repair was added. One function; not a controlled result.
