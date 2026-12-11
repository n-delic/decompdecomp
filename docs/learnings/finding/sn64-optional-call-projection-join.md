---
title: Project a bounded index at the join after an optional call
kind: finding
compiler: SN64 GCC 2.7.2 (as0001) -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-11
---

An N64 graphics updater used the low byte of a loop counter to index records, then conditionally called a routine that retired an entry. Both paths needed the same bounded index at a later record read. The local loop counter was unchanged across the optional call and its address did not escape.

The candidate assigned the byte index both before the condition and after the call. GCC kept the unmasked counter in a new saved-register copy in the condition's delay slot. The common block then masked that copy. In the original, the condition's skip path and the path after the call each supplied the low byte from the original counter register.

Assign the projected byte once at the first common use after the conditional call. The two paths still compute the same value and read the same fields in the original order. The compiler placed the two machine projections on their original paths without introducing the saved-register copy. The application judge improved from 1,505 to 1,300 and the branch, delay slot and subsequent read matched in that region. Changing the intermediate width or spelling each predecessor assignment with an explicit jump had given poorer results on an earlier candidate.

The same source join was tested after a separate optional call later in the function. It restored the branch and the post-call mask, but moved later instruction positions and scored 1,345 in isolation. Combining it with an independent edit that removed an extra index copy improved the saved whole-function score to 1,040. These are partial matching results. Moving a projection is equivalent here because the loop counter does not change and the conditional body does not observe the projected local before the join.
