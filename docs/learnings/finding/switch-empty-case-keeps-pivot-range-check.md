---
title: A pivot-first compare ladder with a lone range check means an empty case above the pivot
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-23
---

The target dispatch of a state switch reads `li B; beq; slti B+1; beqz end; li A; bne end`, B tested first
though the case bodies are laid out A then B. A two-case `switch` gives `beq A; beq B; j end` instead. The source
had a third case above B with nothing to do (`case 0x12: break;`): its own test is deleted, the `slti` range check
it put in the compare tree stays.

A 78-instruction N64 timer: the plain typed rewrite scored 790 with two cases and 0 with the empty `case 0x12:`
(`case 0x13:` was also exact, so the value is not pinned down), judged by the app. From m2c's draft, the switch
alone took 2320 to 1270 under `-g`; decomp-repair `pivot_and_ladder_empty_case_switch`, then
`goto_chain_tail_literal_copy` and `mask_local_retype`, reach 0. One function; the profile needed `-g`, as its
matched neighbours do.
