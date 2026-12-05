---
title: A zero-trip initializer preserved an index register before a byte store
kind: function
compiler: sn-n64-272-0001 -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-05
---

A 66-instruction N64 function copies an index to a local and writes a byte through an address based on the original
index. The saved candidate scored 165 under `gcc-2.8.1-pm-sn-as -G0 -mips3 -mgp32 -mfp32 -O1` and wrapped the byte
store in a one-shot `do` loop.

On SN GCC 2.7.2 with the flags above, removing the store wrapper while leaving the copy as an ordinary assignment
scored 5 in the isolated linked judge. The remaining difference was the register used for the store address.
Putting that same copy in the initializer of `for (copy = index; 0; ) {}` and leaving the store unwrapped scored 0.
The app verified the linked bytes and recorded the match under that profile. The initializer executes once, the
empty loop body never runs, and the subsequent store still uses the original index.

The score of 165 was measured under the old profile. The plain assignment and zero-trip initializer were compared
under the same new profile. The match uses allocation scaffolding. No compiler pass or broadly applicable source
pattern was established by this case. The existing `operation_scope_unwrap` can remove one-shot wrappers and
`copy_chain_fence` can fence the first of two successive copies, each targeting a different source shape.
Keep the zero-trip initializer as a manual diagnostic when the exact diff isolates this register choice. A scalar
copy followed by a store alone gives too little evidence to propose extra loops automatically.
