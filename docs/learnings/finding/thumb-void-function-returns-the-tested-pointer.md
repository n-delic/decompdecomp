---
title: a Thumb function drafted void returns the pointer it tested
kind: finding
compiler: old_agbcc -mthumb-interwork -O1
evidence: observation
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags: an 18-instruction GBA callback setter that
resolves a heap handle (inlined helper) and stores its argument at `p + 0x20`. The target copies the resolved value
(`adds r0, r1, #0`), tests r0 and stores through r0. m2c wrote the function `void`; the saved best (210) then lost the
copy, because the compiler kept using r1.

The source change, and the measured result before and after (scores, the judge used): return the pointer
(`return p;`, type `void *`). With the app's judge-worker: 210 -> 80 to 90 at -O2, 0 under `-O1` or
`-O2 -fno-cse-skip-blocks`. The function was recorded matched under `-O1`, with a plain
`if (entry) entry = (u16 *)(*entry + base);` in the helper and its `do { base = *anchor; } while (0);` kept (235 without
it). The library rule is `thumb_void_returns_tested_pointer`.

Failed experiments that would otherwise be repeated: with the function `void`, about 60 spellings of the helper and the
caller (local copies, struct and union returns, loops, `switch`, dead reassignments) never made the copy.

What is controlled evidence and what is one function: one function; the scores are from the exact judge.
