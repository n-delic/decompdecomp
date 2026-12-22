---
title: a sorted insert's shift as `while (k-- > 0)` on a fresh u32, under `if (i != n) { } else { p = n; }` (KMC GCC 2.7.2 -O2 -g)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-22
---

A 50-instruction N64 function that finds where a value belongs in a sorted index list, moves the tail up one and
stores it. Exact compiler and flags: `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g` (the project default plus `-g`,
as its matched neighbours).

The source change, and the measured result before and after (the app's judge, confirmed with `suggest`), from the
closest attempt at 280:

- `t = n - p; if (t != 0) { t = t - 1; do { } while (t-- != 0); }` -> `u32 k; k = n - p; while (k-- > 0) { }`:
  280 -> 210 alone.
- `if (i == n) { p = n; } SHIFT` -> `if (i != n) { SHIFT } else { p = n; }`: 280 -> 210 alone (the target's
  `beql $a1, $a3; move $t0, $a3` and the `j` over the store's first instruction).
- Both: 0.

Failed experiments that would otherwise be repeated:

- Under `-g`, `while (k-- != 0)` compares the decremented counter with -1 (`beq`/`bne` against `li -1`), signed or
  unsigned (1325).
- A signed `while (k-- > 0)` gives `blez`/`bgtz` where the target has `beqz`/`bnez` (610).

What is controlled evidence and what is one function: the compare forms are compiler behaviour seen on several
variants of this one function; the if/else placement is this function only. decomp-repair
`guarded_difference_countdown_while` and `full_index_guard_else_shift` (#4650).
