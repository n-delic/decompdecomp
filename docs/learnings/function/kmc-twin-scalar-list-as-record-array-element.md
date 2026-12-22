---
title: A look-alike's scalar (count, pointer) list is element argN of a record array, its pointee widened to the target's stride (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 132-instruction nearest-point search in an N64 racing game, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`. The saved
best was m2c's draft (5797), with locals read before they are set. A matched neighbour (85% similar code, the same
`IndexedRow D_8016A144[]` record) runs the same loop over a scalar `u16` count and a scalar `Vec3s *` list. The target
differs in two ways. It reads the count and the pointer at `T + (arg1 << 3)` and `T + 4 + (arg1 << 3)` (`sll 16; sra 13`
on the `s16` parameter). It also scales the point index by 8 (`sll 16; sra 13`), not by 6 (`sll 1; addu; sll 1`).

The source change, and the measured result before and after (scores, the judge used):

The neighbour's C, with its two globals replaced by one record array indexed by the extra parameter, and the pointee
record widened to 8 bytes:

    typedef struct { s16 x, y, z, w; } Vec4s;
    typedef struct { u16 count; Vec4s *points; } PointList;
    extern PointList D_80153258[];
    ... i < D_80153258[arg1].count ... D_80153258[arg1].points[j].x ...

- The neighbour's C with the record array but `Vec3s` points: 1270 (`fast_judge.py`, the app's judge-worker).
- The same with the 8-byte `Vec4s`: 0, and the app's `compile_and_diff` recorded it as matched. No profile change.

Failed experiments that would otherwise be repeated:

None. Tuning the m2c draft was not tried: it is not the source's shape. Earlier attempts on the draft stayed at 5797
after 20 tries.

What is controlled evidence and what is one function:

This is one function. The rule generalises: when a matched look-alike shows the algorithm, the target's address
shifts give the record strides (here the list's 8-byte entries and the points' 8-byte elements). A look-alike whose
globals are scalars where the target indexes a table has different opcodes, so an identical-opcode twin search does
not offer it. That gap is repair request 1797971322-ef3c.
