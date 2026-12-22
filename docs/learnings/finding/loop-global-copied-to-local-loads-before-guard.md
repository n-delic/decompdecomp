---
title: loop global copied to local loads before guard
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

A 52-instruction N64 function with two guarded loops over a record array. Compiler: KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2`.

The saved near-match copied a global into a local before a `for` loop (`k = G; for (..) { .. p->x - k; }`). The local's
`lui`/`lw` came before the loop's entry test; the target loads it after the test and after the `move` of the other
hoisted value. Reading `G` directly in the loop body lets loop.c hoist the load there: 120 -> 0 (app judge).

Removing the saved best's `do { } while (0)` fences and word local around the other global alone changed nothing useful
(160), so they were not needed either way. The other arm's `k = 0x10 - G;` before its loop stays a local.

One function; library rule `loop_global_copy_inline` (decomp-repair #4463).
