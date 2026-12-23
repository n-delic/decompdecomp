---
title: m2c's loop guarded by its start value is a for loop (old_agbcc)
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: observation
date: 2026-12-23
---

A 42-instruction GBA number-to-digits routine, old_agbcc `-mthumb-interwork -O2`. m2c left its first loop (the
largest power of ten not above the value) rotated: `d = 1; if (n >= 1U) { do { d *= 10; } while (d <= n); }`.

The source change: `for (d = 1; d <= n; d *= 10) {}`. The guard is the loop's own test at the start value, so it is
the same program. Judged by the app's judge: the typed source with the rotated loop 350, with the `for` 0; the saved
machine draft 965 -> 615 (its other errors are the wrong store widths and a shadowed local). Also needed for 0: the
quotient in a `u8` local (a `u32` one scores 200) and `buf[i++]` or m2c's `i = (t = i) + 1` (`buf[i] = c; i++;` 580).

`prove_chain.py --families all` found no child from any of these states. decomp-repair rule
`guarded_start_value_do_for` (PR 4940) now offers the loop rewrite.

One function; the rule's children on the three states above were scored with the judge.
