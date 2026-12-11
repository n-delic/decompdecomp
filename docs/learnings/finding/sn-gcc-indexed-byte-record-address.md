---
title: Indexed byte-record addresses change offset placement in SN GCC
kind: finding
compiler: SN GCC 2.8.1 (sn-n64-281) -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: controlled
date: 2026-12-11
---

Three 25-instruction N64 routines staged an address before passing the loaded word to another
function. Each saved candidate took the address of an element in a generated
record view. That view consisted of a byte-array pad followed by an array of
fixed-width byte records. Each candidate scored 5 because the two source registers of a single MIPS
`addu` were reversed.

Derive the offset from the pad and the stride from the record width. The
following examples use fictional identifiers and offsets.

```c
word = (s32 *) ((u8 *) object + (index * 4) + 0x14);
send((*word));
```

The displacement can also stay at the sole dereference of the staged
address.

```c
word = (s32 *) ((s32) object + (index * 4));
send(M2C_FIELD(word, s32 *, 0x24));
```

The isolated ROM judge replayed the three baselines at 5 and scored both
rewrites at 0 for every routine. Each comparison held the toolchain, flags,
surrounding C and target fixed. The generated struct-member form consistently
produced the reversed operands. The responsible compiler pass remains
unverified.
