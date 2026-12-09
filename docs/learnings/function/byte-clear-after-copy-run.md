---
title: Sink a byte clear past the copy whose load comes first
kind: function
compiler: KMC GCC 2.7.2 (-G0 -mips3 -mgp32 -mfp32 -O2)
evidence: verified
date: 2026-12-09
---

An N64 initializer copies fields from one record into another. At the end of
the function, the target loads a word from the source record, clears a byte in
the destination record, and then stores the loaded word at a different
destination offset.

The saved C put the byte clear before the final group of assignments. Moving
the clear after the group, including the whole word copy, scored 0 from 60
under the app's exact judge. The compiler scheduled the clear between the word
load and its store. The statement scopes around the copies stayed in place.

The existing draft and beam pass offered 908 other candidates. The direct
store-run and store-order climb checks also missed the move. The
`byte_clear_after_copy_run` repair checks the target's registers and offsets
for both loads, their stores, the literal store and the zero store. It also
checks that the destination fields do not overlap.

The score is measured for one function. The synthetic test covers the rewrite
with nested scopes and exercises rejection when the target lacks matching
load/store flow or the destination fields overlap.
