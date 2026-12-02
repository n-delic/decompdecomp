---
title: Level loader: -O2, goto tails behind a sibling arm, fence ending before the terminator
kind: function
compiler: SN64 GCC 2.8.1 -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: verified
date: 2026-12-02
---

A 586-instruction N64 level loader (builds an asset name with sprintf, appends a difficulty/mode suffix letter by
scanning the name for '.', appends "PAK", loads it, then fills sound and entity tables in three loops). The app's
profile was -O1; the target's prologue saves interleaved with the opening struct copies mean the second scheduler
ran: it is -O2 (`compiler_experiments` trial, applied with `suggest`).

Steps (scores under -O2, the app's judge-worker; earlier steps from the previous agents' notes):
- plain rewrite at -O2 from a 16055 -O1 best: 20785; m2c's do-while string scans with per-arm literal stores 9480;
- the second loop's exit test as `for (i = 0;; i++) { u32 idx = i; if (idx >= n) break; ... }`, or equally the
  `while (1) { if (c) {...} else break; }` form (`loop_else_break`, which reaches 0 from the plain `for` here): the
  head test and `j` back the target has (3135 -> 0 measured on the final source);
- direct stores in both arms instead of a value variable (`carried_store_arms`, 420 -> 0 measured);
- the three 'C?' suffix tails (`*p = 'C'; p += 1; *p = 'A'; p += 1; *p = c2; goto out;`) written as labels after
  the second mode arm instead of in place (decomp-repair `arm_goto_tail_outline`, 1010 -> 0 measured);
- `do { *q++ = 'P'; *q++ = 'A'; *q++ = 'K'; } while (0); *q = 0;` with the terminator outside the fence: the
  last two rows (`addiu $a0, $sp, 0x10` before `lui %hi(sTwoPlayerMode)` for the loader call) went 60 -> 0;
  `fence_edge_out` finds it.

Failed at 60: prototypes of the loader (u8, unprototyped, pointer), a local copy or volatile read of the global,
a pointer local for the name, fences that end between the two argument setups or include the call (920/900).

Controlled: each step above was measured by reverting it alone in the exact source. One function.
