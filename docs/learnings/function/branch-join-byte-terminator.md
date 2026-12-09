---
title: Restore adjacent byte terminator at the padding-loop join
kind: function
compiler: KMC GCC 2.7.2 (-G0 -mips3 -mgp32 -mfp32 -O2)
evidence: verified
date: 2026-12-09
---

An N64 text-buffer writer pads to an index when the current string is too short.
The branch that skips the padding computes the indexed address in its delay slot
and jumps to the byte store. A second address calculation and an adjacent zero
store follow it on both paths.

The saved attempt kept the zero store within the padding arm and wrote the byte
after the join. Writing the byte in both arms and clearing the adjacent byte
after the join took the isolated exact judge from 35 to 5. The existing
`ptr_int_addu_cast_swap` rewrote the second address calculation to commute its
operands, taking the score to 0.

The prior all-family trial did not generate the branch rewrite from the
score-35 attempt. Copying a post-join store into the arms alone has no way to
recover a terminator that the draft incorrectly guards. The new
`branch_join_byte_terminator` family requires the target branch to land on the
value store and the zero store to follow at the adjacent offset of the same
indexed address.

This is a measured result for one N64 function with the profile above. The
synthetic tests exercise the corresponding rewrite and require the target
evidence before changing where the terminator runs.
