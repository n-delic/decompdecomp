---
title: cfront vtable entry call
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: observation
date: 2026-12-07
---

What the function (or case) looked like and the exact compiler and flags: an 83-instruction N64 object
initialiser (IDO 7.1 -O2 -mips2 -G 0, the function's own profile) making four virtual calls through cfront-style
vtables: each entry is an `s16` this-adjustment, a pad and the method pointer (`lh off,K(vt); lw fn,K+4(vt); addu a0,off,obj`).
m2c held each vtable pointer in a temporary (`temp_v0_2 = M2C_FIELD(arg0, M2C_UNK **, 0x27C);`).

The source change, and the measured result before and after (scores, the judge used): with
`typedef struct { s16 off; s16 pad; void (*fn)(); } M2C_VTableEntry;` each call written
`M2C_FIELD(arg0, M2C_VTableEntry **, 0x27C)[4].fn(arg0 + 0x1A4 + M2C_FIELD(arg0, M2C_VTableEntry **, 0x27C)[4].off, 1)`
and the temporaries dropped: 19 -> 0 (app judge). The frame shrank 0x80 -> 0x70 (each IDO local is a slot) and the
vtable base came out in `$v0` instead of `$v1`. decomp-repair family `cfront_vtable_entry_call` emits it as one child.

Failed experiments that would otherwise be repeated: inlining the temporaries as raw `M2C_FIELD` offsets fixed the
frame but left `$v1` (30); block-scoped temporaries, one shared base local, `u8`/`s32` base types and a 4x4 matrix
(earlier agent) all stayed at 19 or worse.

What is controlled evidence and what is one function: one function; the register effect is a hypothesis.
