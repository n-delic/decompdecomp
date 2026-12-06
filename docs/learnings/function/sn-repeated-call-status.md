---
title: SN GCC reuses one status local across two call paths
kind: function
compiler: sn-n64-272-0001-as0004 -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-05
---

A long N64 routine calls the same draw helper on two paths and tests the
low byte of its result after intervening calls. Both target paths save
the full returned word in the same callee-saved register. The saved
function scored 3115. An alternate SN assembler profile scored 175.

The source reached 20 after declaring a separate resource helper with
the word return used by the caller and staging an address bias before
the subtract, shift and mask that compute the argument. The resource
wrapper's target assembly passes the inner result through the return
register. The tested caller's declaration expresses that observed ABI.

Reusing one signed word local for the draw helper's two results reached
0 under the alternate profile, which the app applied for this function.
Each call and low-byte test stayed at its original site. The final
archive also moved the surviving declaration. In the isolated replay,
moving only the declaration scored 20. The existing Rust
`saved_int_local_reuse` family generated a score-0 candidate from the
20 source while retaining the original declaration position.
