---
title: A missing multiply nop after add.s is a -g line entry: one-line body with one break (KMC GCC 2.7.2)
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: controlled
date: 2026-12-22
families: debug_assembler_layout
---

What the function (or case) looked like and the exact compiler and flags:

A 29-instruction N64 float leaf (part of a rotation matrix from four floats) that stored three results. The target has
`add.s; nop; mul.s`; the saved best, under the project's `-G0 -mips3 -mgp32 -mfp32 -O2`, had every other instruction
and no `nop` (100).

The source change, and the measured result before and after (scores, the judge used):

cc1 writes no nops; KMC's `as` adds the VR4300 multiply workaround, and a `-g` line entry (a `.section .line` switch)
makes it forget the previous instruction, so it pads the next `mul.s`. With `-g` and the whole body on one line except
a single break before the second or third output store: 0, byte-identical (app judge; saved as the function's own
profile).

Failed experiments that would otherwise be repeated:

- `-g` or `-g3` with one statement a line: 200 (two more nops, after the loads).
- One line, or a break elsewhere: 100, 60 or 160. Without `-g` every layout is 100.
- `-O1`, `-O3`, `-mips2`, every SN profile and GCC 2.8.1: 100 (`-O3`) to 9660.

What is controlled evidence and what is one function:

Controlled: the line-break grid on one source. One function; `search_flags` does not find it because it scores the
source's own lines (repair request 1797957146-2604).
