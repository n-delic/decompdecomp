---
title: Bytes unpacked in two statements through a byte cast keep two stale references and outrank the loop pointers (22287 -> 0)
kind: function
compiler: sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-21
---

An N64 mesh renderer of 11,875 instructions: a `switch` in an outer loop with ten face loops made from four templates
(quads and triangles, plain and environment mapped). The saved best (22287) was one long search result with its own
locals in every loop. It was replaced by one source written from the four templates, and every step below was measured
on all ten loops at once.

What decided the match, with the score of the exact source when only that is taken out:

- **Texture coordinates unpacked in two statements, through a byte cast** (173366). `s0 = (u8)(uv >> 8); s0 *= 16;`
  gives the same `srl; sll` as `s0 = (uv >> 8) << 4;`, but `flow.c` has counted four references before `combine.c`
  folds the pair, and combine does not take them back. `global.c` ranks by `floor_log2(refs) * refs / live`, so eight
  coordinates move above the loops' strength-reduced pointers and get `$t3`-`$t8`. Without the cast
  (`s0 = uv >> 8; s0 <<= 4;`) cse reads the shifted word, the first set is dead before flow, and the counts stay low
  (54417).
- **The same for byte loads** (107171): `s0 = p[0]; s0 *= 16;`, not `s0 = p[0] << 4;`. Each load is followed by its own
  scaling: all the loads first and then all the shifts is 190561. The operator matters too: `<<= 4` in place of `*= 16`
  at every site is 131816.
- With both kinds in one expression the exact source is 210193, and `byte_unpack_stage`'s first child of it is 0.
- **Depths declared in each face's block**, not once for the function (525): the target has the first depth in a
  different register from one template to the next.
- **A loop-invariant halfword in a local of the arm.** Two loops never store the palette number to its stack slot: it is
  a `u16` of that arm, and only its double, hoisted by loop.c, is spilled.
- **The raw word kept in its own local** beside the value made from it (540): `u32 word = face[1]; ...; clut = (word >>
  12) + table[palette];`. One local for both gives a late `srl` into another register.

How the missing references were found: the listings had the same instructions, so the priority table was solved
backwards. The target's register order gives an interval for each pseudo's priority; the live lengths are known, so the
interval is one of references, and the coordinates needed exactly one or two more per loop.

Failed: `do { } while (0)` around the normal projection or the packet macros (barriers for the first scheduler, +100 to
+570 rows); declaration order and packing through function-level temporaries (they float to the top of the block);
direct loads into the coordinates (`s0 = uv; s0 >>= 8;`: the `lhu` lands in the coordinate's own register).

The match keeps one unused `u8 [0x50]` local that sizes the frame: the target never touches those bytes, so what was
declared there is not known.

The references are read from the allocation dumps of this one function; the family for them in decomp-repair is
`byte_unpack_stage`.
