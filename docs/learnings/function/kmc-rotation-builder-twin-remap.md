---
title: A rotation-matrix builder from its other-axis twin, and a table-base local for the frame (KMC GCC 2.7.2 -g)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:
a 63-instruction transform builder: identity matrix, then `lwc1` sine and cosine from one float table by angle,
three vector components, `neg.s`, two products of `sub.s`, stores across a 4x4 matrix. `gcc-2.7.2-kmc
-G0 -mips3 -mgp32 -mfp32 -O2 -g`, frame 0x28.

The source change, and the measured result before and after (scores, the judge used):
the m2c draft scored 2578 (1400 under `-g`). A matched function of the same length, the same builder about another
axis, gave the shape: named `f32` locals for sine, cosine, the three components and the negated sine, the cosine
stores first. With the store offsets and product operands renumbered from the target it scored 10 (frame 0x20).
A local holding the table's address (`base = table;`, both loads through it) made it 0, as the library's
`symbol_address_local` does; an unused `s32 pad[2]` also scores 0 and is what was submitted.

Failed experiments that would otherwise be repeated:
with named product temporaries the floats rotated registers (60), and no statement order, declaration order or
inlining of single temporaries over 544 variants changed that; dropping the product temporaries for the twin's
expression form did.

What is controlled evidence and what is one function:
one function; the judge accepted the exact bytes.
