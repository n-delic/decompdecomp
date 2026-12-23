---
title: later list walk reuses dead pointer locals
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-23
---

A 94-instruction free-list function (unlink a block from a list, insert it sorted into the free list, walk the free
list merging neighbours), with `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g` (the `-g` alone took the typed rewrite
from 720 to 255, leaving register rows only).

The merge walk had no locals of its own: it reused the earlier pointer local for the unlinked block as its cursor
(dead by then) and the insertion's cursor as its next pointer, except for one `lw` of the next pointer, which the
library's `sibling_block_local_split` gives a new local. Scored by the judge: own cursor and next 255; cursor renamed
85; cursor and next renamed 5; after the split 0. The `$aN` rows are what tell: the walk's cursor sits in the register
the first list's block had, and its next pointer in the register of the insertion's cursor.

Failed: `prove_chain --families all` from the 255 source stopped at 90 (`function_local_block_decl`);
`dead_scratch_reuse`, `later_local_reuse` and `phase_donor` added nothing. Queued as a repair (1797990209-d79c).

Controlled: the scores above. One function only.
