---
title: a record member store keeps the member offset with the row pointer (KMC GCC 2.7.2)
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A nested loop over two 3x3 matrices stores `dst[j][i]` at a member offset. The target adds the offset to the row
pointer and then the element's offset (`addiu $v0,$t1,0x30; addu $v0,$t4,$v0; swc1 $f4,0($v0)`); a byte-offset
cast store (`*(f32 *)((u8 *)dst + i + j * 0xC + 0x30)`) gives `addu $v0,$t4,$v0; swc1 $f4,0x30($v0)`.

The source change, and the measured result before and after (scores, the judge used):

A counter of elements (`i < 3`) and the stores as record members (`((Xf *)dst)->n[j][i]`): 1175 -> 0 in the app's
judge. The loop change alone scored 785, the member stores alone (indexed `i >> 2`) 755.

Failed experiments that would otherwise be repeated:

`((f32 (*)[3])((u8 *)dst + 0x30))[j][i]` folds the 0x30 into the store again (785). Members of `u8` type read
through `*(f32 *)&` with the byte counter kept changed nothing (1175).

What is controlled evidence and what is one function:

One function; scores compare whole candidates.
