---
title: a record pointer local is not the same as subscripting the global (KMC GCC 2.7.2 -g)
kind: finding
compiler: gcc-2.7.2-kmc
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:
a 37-instruction N64 lookup over a global pointer to 0x24-byte records, an outer counted loop and an inner 4-entry
member search. `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g` (`-g` added to the profile: the target keeps an empty
epilogue delay slot). The saved best walked two cursors by hand (790).

The source change, and the measured result before and after (scores, the judge used):
typed records and plain `for` loops with `rec = &G[i];` and `rec->m` accesses: 325 without `-g`, 145 with it (one
`move` short, and the counter and record registers differ). Every access written `G[i].m` with no local: 0 (exact,
the app's judge). The target keeps a second copy of the record pointer for the member reads, which loop.c only makes
from the subscript form (hypothesis, not checked in the compiler source). The 8-byte frame appears in both.

Failed experiments that would otherwise be repeated:
`prove_chain.py --families all` from the `rec` form improves nothing (91 children); `row_pointer_inline` covers only
`p = TABLE[i]; p[k]`. Queued as a repair request (element pointers, `p = &G[i]; p->m` to `G[i].m`).

What is controlled evidence and what is one function:
one function; the two forms were judged with everything else equal.
