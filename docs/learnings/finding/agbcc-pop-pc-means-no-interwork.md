---
title: agbcc functions returning with pop pc were built without -mthumb-interwork
kind: finding
compiler: old_agbcc
evidence: observation
date: 2026-12-13
fix: A target that returns with `pop {..., pc}` in a `-mthumb-interwork` project: try `old_agbcc -O2` (no interwork) as the function's own profile, through a compiler experiment.
---

What the function (or case) looked like and the exact compiler and flags:
A GBA game built with `old_agbcc -mthumb-interwork -O2`. Some functions (libc's memset, memcpy and strlen, and a
function of a sound driver's area) end `pop {r4, pc}` instead of `pop {r4}; pop {r0}; bx r0`.

The source change, and the measured result before and after (scores, the judge used):
No source change for the return. With `old_agbcc -O2` the same C went to 0 under the app's judge: 15 -> 0, 210 -> 0
(strlen), and memset and memcpy the same way after their loops were right (`while (n-- > 0)` for memset; `n--` and
`*((u32 *)src)++` for memcpy, 60 -> 0).

Failed experiments that would otherwise be repeated:
Under `-mthumb-interwork` no source spelling gives `pop {.., pc}`.

What is controlled evidence and what is one function: five functions of one game. Many other `pop pc` functions in
it read registers they never set and look hand-written; this says nothing about them.
