---
title: A resolved handle copied through sb is reached except for one reload register (unsolved)
kind: finding
compiler: old_agbcc -mthumb-interwork -O2 -fno-rerun-cse-after-loop
evidence: observation
date: 2026-12-23
---
What the function (or case) looked like and the exact compiler and flags:

A 154-instruction GBA function (`old_agbcc -mthumb-interwork -O2`): a heap handle is resolved into r1, moved to `sb`, copied to r5 (`mov sb, r1; mov r5, sb`), then a flag byte address is built in r2 and `ip`.

The source change, and the measured result before and after (scores, the judge used):

Under `-fno-rerun-cse-after-loop`: a `static inline` resolve on the slot (with the dead bit 16 test), its result in a `u32`, `do { } while (0);`, then `c = (Child *)h;`: 30 (app judge-worker), only the flag address (r0 for r2) and one later reload register differ. The default flags give 1585.

Failed experiments that would otherwise be repeated:

Some tens of thousands of compiles of resolve spellings, loop placements, dead statements and whole-body inline functions never gave both the `sb` copy and r2. Forms without the copy do build the address in r2, after an earlier reload through r1.

What is controlled evidence and what is one function:

One function, unsolved. That the address register follows the reload round-robin from an earlier reload through r1 is a hypothesis read from the reload dumps, not confirmed in a matching build.
