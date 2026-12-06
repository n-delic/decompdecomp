---
title: peeled sentinel scan do while
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-05
---

What the function (or case) looked like and the exact compiler and flags:

A 20-instruction N64 search leaf (KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2`): walk 8-byte records from a table
pointer, return 1 when a record's halfword minus one equals the masked argument, 0 at the 0xFF sentinel. The target
computes `andi a0,a0,0xffff` and `li a1,0xff` before the table loads.

The source change, and the measured result before and after (scores, the judge used):

m2c's peeled form (`v = *(u16 *)p - 1; for (;;) { p += 8; if (v != key) { t = *(u16 *)p; if (t == 0xFF) return 0;
v = t - 1; continue; } else return 1; }`) scored 120 (4 reordered rows: the mask and the constant scheduled after the
first load). The plain loop is exact (0, app judge and `fast_judge.py`):

```c
do {
    if ((*(u16 *)p) - 1 == (arg0 & 0xFFFF)) return 1;
    p += 8;
} while ((*(u16 *)p) != 0xFF);
return 0;
```

decomp-repair's `peeled_scan_do_while` family makes this rewrite; its child of the saved best judges 0.

Failed experiments that would otherwise be repeated:

Inlining the hoisted `__repair_argument_mask` back into the compare alone stays at 120: the loop shape is the cause.
`prove_chain.py --families all` judged 176 children of the peeled form, none better.

What is controlled evidence and what is one function:

One function; the matched neighbour that walks the same table is written as the same do/while.
