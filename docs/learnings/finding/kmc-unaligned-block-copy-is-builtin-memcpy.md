---
title: an alignment-tested 16-byte copy with two loops is a builtin memcpy (KMC GCC 2.7.2)
kind: finding
compiler: gcc-2.7.2-kmc
evidence: verified
date: 2026-12-23
---

A 74-instruction N64 row-rotation routine (`-G0 -mips3 -mgp32 -mfp32 -O2 -g`) copying 0x800 bytes into a stack buffer:
`(src | dst) & 3`, then a `lwl`/`lwr` loop and an `lw` loop of 16 bytes each. A saved best wrote both loops out in C.

`memcpy(buf, arg0, 0x800);` gives that code (decomp-repair `alignment_tested_copy_memcpy`): the typed rewrite with the
loops written out scored 10, with `memcpy` 0. The saved best also read `buf[j & 7]` for every row although the target
steps the buffer by 0x20 a row (`addiu $a2, $a2, 0x20`); with `s = (u32 *) (buf + i * 32);` per row and a
`for` storing through `*d++` it was exact.

One function; the copy shape is what GCC's builtin emits for an unknown alignment.
