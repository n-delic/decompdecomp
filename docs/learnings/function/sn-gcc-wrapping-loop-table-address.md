---
title: SN GCC wrapping-loop limit and table address
kind: function
compiler: SN GCC 2.8.1 (sn-n64-281) -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: controlled
date: 2026-12-11
---

A 44-instruction N64 table search wraps an incoming index, tests whether
it has already visited the selected index, and conditionally continues.
The starting draft scored 750. Matching the target's first iteration
and return conditions was a semantic correction. The historical
corrected candidate scored 230. Caching its limit scored 110 before
the final table-address rewrite.

These linked ROM-judge trials use the same compiler and a controlled
corrected loop with a single scaled-index assignment beside the load.

| Source shape | Score |
| --- | ---: |
| Global limit read at the wrap check, separate scaled offset | 125 |
| Snapshot the global limit before materializing the table base | 5 |
| Keep the global wrap check and form the address as `index * 4 + base` | 120 |
| Snapshot the limit and form the address directly | 0 |

The target loads the limit before the table base and uses the saved
value in the signed wrap comparison. The address forms differ in which
operand appears first in the address addition. With a scaled local
the compiler put the base first, while writing the expression at the
load put the scaled index first. A repeated multiply was neutral in
the historical search. These results measure one function. The
compiler pass responsible for the operand order remains unverified.

The cache candidate requires a read-only loop with a plain scalar bound.
The address candidate substitutes a single-use signed offset into its
adjacent load. Compiler-facing repairs start from the corrected loop.
