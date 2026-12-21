---
title: IDO -O1: one byte stored to three table columns with andi between is a reversed chained assignment
kind: finding
compiler: ido-5.3 -g3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags: four small state handlers in an N64
racing game built by IDO 5.3 (`-g3 -O1 -mips1 -G 0`) copy one byte of a record (the low byte of an s16 member)
into three adjacent byte columns of a 0x2C-byte table row, twice. The target loads the byte once (`lbu $s1`),
stores it to the LAST column first, then masks it (`andi $s0, $s1, 0xff`) before each of the other two stores.
m2c writes a `register u8 temp_s1` and three stores in address order, which scores 220 with two `andi` missing.

The source change, and the measured result before and after: one chained assignment per byte, written right to
left, `C[i * 0x2C] = B[i * 0x2C] = A[i * 0x2C] = rec->h368;` (A the column stored first), the temporary and its
declaration dropped. The `andi` is the conversion of each assignment's u8 value; a statement per store has none.
Fast judge (read-only, linked): 220 -> 0 on all four handlers. Reading the member as the s16 the function names
elsewhere (`M2C_FIELD(p, s16 *, 0x368)`) and as the u8 low byte (`0x369`) both judge 0; the s16 spelling is the one
the rest of the function uses.

Failed experiments that would otherwise be repeated: the chain in address order (A = B = C = x) and chains that
keep the register temporary (`C = B = A = temp = x`) score 675 to 1657; the existing chain step offered only
those, so the greedy search stopped at 220.

What is controlled evidence and what is one function: four functions of one game, same shape, all exact with the
same rewrite; the lift's chain step now offers the reversed chain without the temporary (multi-racing sweep).
