---
title: A u8 buffer read at a global's stride plus a header and a stepped row offset is an outer record with a byte-row member
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

A 59-instruction N64 save-slot finder walks five 0x5DC-byte entries of the current slot (a global index times 0x2300),
tests two flag bits at entry byte 1 and, at the first free entry, publishes its address, starts a text window on it and
sets bit 2. The target reads the flag byte off the symbol, `lui $v1, %hi(SYM+0x5A1); addu $v1, $v1, $v0;
lbu $v1, %lo(SYM+0x5A1)($v1)` (GAS's expansion of `lbu $v1, SYM+0x5A1($v0)`: cc1 kept the symbol in the address), while
`SYM+0x5A0` is hoisted into `$t0` only for the published pointer, `(G*0x2300 + $t0) + off`. The saved best spelled it as
m2c does: `extern u8 SYM[]; base = SYM + 0x5A0; t = base[1 + off + G*0x2300];` with `off += 0x5DC` stepped beside the
counter, 280 (the read went through `base`: `lbu 1($v0)`).

The source change: the buffer is an array of records whose rows start after a header,
`typedef struct { u8 hdr[0x5A0]; u8 e[5][0x5DC]; u8 pad[0x14]; } SaveSlot; extern SaveSlot SYM[];`, read at each site
as `SYM[G].e[i][1]` and published as `SYM[G].e[i]`, with the counter as the row index (the offset local dropped).
280 -> 0 in the app's isolated judge, confirmed matched by the app. The loop form does not matter: the saved best's own
`for (;;)` with `a3 += 1` in both arms and the bound test at the bottom is 0, and so is a plain `for (i = 0; i < 5; i++)`
with an inner record type (`.e[i].flags`).

Failed experiments, same flags: a flat index on the byte array, `SYM[G*0x2300 + i*0x5DC + 0x5A1]`: 805 (loop.c hoists
`SYM+0x5A1` into a register too); the same with a user `base` for the pointer: 550; a 2-D byte array
`u8 SYM[][0x2300]` read `SYM[G][i*0x5DC + 0x5A1]` (either term order): 660, so the 0x5A0 header has to be a member of the
outer record, not an index term; the outer record read through an element pointer local (`e = &SYM[G].e[i]; e->flags`):
530.

Controlled: the six spellings were judged on one function with one judge, so "header as a member, rows as a member
array, subscript at each site" is what this compiler needs here; why cc1 keeps `SYM+0x5A1` in the address only for the
member-array form (expand_expr folding the member offset into the symbol constant before loop.c sees it) is a
hypothesis, not read in the source. Only one function. The pinned decomp-repair v0.6.716 (`prove_chain --families all`:
400 of 518 children, none below 280) and a 0.6.1126 build (164 children, no record family fires) have no such rewrite;
it is on the repair list as 1797908189-10d7.
