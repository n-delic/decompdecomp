---
title: agbcc -O2's second cse rewrites dir-- on a known-zero register as result - 1
kind: finding
compiler: old_agbcc -mthumb-interwork -O2 / -O1
evidence: controlled
date: 2026-12-23
---

A 32-instruction GBA hit-side test, old_agbcc with -mthumb-interwork. Two zero locals (`result = 0; dir = 0;`), then a
kind switch doing `dir--`. The target keeps `subs r1, #1`; our -O2 build has `subs r1, r4, #1`, because the second cse
pass (flag_rerun_cse_after_loop, on at -O2, off at -O1) knows both registers hold 0 and takes the longer-lived `result`
(seen in the `-dj -ds` dumps; the first cse left `dir` alone in a probe that kept it alive longer).

Source changes from the saved best (50, -O2 and -O1 alike), all four needed:
a stray `f32` parameter dropped, a `p_2 = p` alias dropped, `ax = a->x; dx = b->x - ax;` (the target loads `a->x` first),
and the switch written so that -O1 keeps `dir` (an inline `IsKind()` predicate, or an emptied `do { } while (0);`
before `dir--`). Scores: all four at -O2: 10; all four at -O1: 0 (exact). The first three alone under -O1: 10.
Rule: `thumb_stray_float_param_alias_rhs_load_first` (decomp-repair #4777).

Failed at -O2 (all 10): switch/if spellings, inline helpers, do-while(0) placements, struct/union wrappers for `dir`,
reordered declarations. Changing `dir` to s8/s16 gives `movs r1, #0xff` or a literal-pool -1.

Controlled for this one function; other agbcc games were not tried.
