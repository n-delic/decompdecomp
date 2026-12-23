---
title: A quarter-turn table lookup keeps its sra when the index is a byte offset
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: controlled
date: 2026-12-23
---

An N64 orbiting-object spawner (158 instructions, KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2 -g`) reads a float
sine table by a fixed-point angle: `lw; addiu 0x4000; sra 2; andi 0x3FFC; lui $at; addu; lwc1`.

The source change and result: `gSineTable[((angle + 0x4000) >> 2) & 0xFFF]` (an `f32[]` indexed) compiles to
`andi 0x3FFC` on the angle itself, with the `sra` (and, for the cosine, the `addiu`/`sra`) folded away: four rows
missing, score 400. The byte-offset spelling `*(f32 *) ((char *) gSineTable + (((angle + 0x4000) >> 2) & 0x3FFC))`
keeps them: score 10. The last 10 were the frame, 16 bytes of an unused `s8 name[16];` as sibling functions of the
same file declare, then 0.

Failed experiments: none beyond the indexed form.

Controlled: the two spellings differ only in the lookup. The unused buffer is one function.
