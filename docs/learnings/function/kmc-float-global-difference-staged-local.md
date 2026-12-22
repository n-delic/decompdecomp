---
title: a float global's difference test with the global read into a local the subtraction overwrites, so every later read reloads (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags: a 98-instruction N64 racer-slot update, KMC
GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`, a loop over records with a timer arm
`if ((G - T[i] > 6.0f) || (G < T[i])) { T[i] = G; r[0x2BB] = r[0x2BA]; r[0x2BA] = (s8) randomFloat(3.0f); ... }`
on a float global `G`. The target loads `G` three times: `lwc1 $f2, %lo(G); lwc1 $f4, (T); sub.s $f2, $f2, $f4` for
the first test, `lui; lwc1 $f0, %lo(G)` again after its `bc1t` for the second (it keeps `T[i]` in `$f4`), and once more at
the arm's head. Ours kept the first load in its own register for the second compare (`c.lt.s $f6, $f4`) and, once the arm's
store order was right, in the arm too (`bc1tl` with `swc1 $f4` in the slot).

The source change, and the measured result before and after (app judge-worker, confirmed with `compile_and_diff`):
1. `G` first read into a float local that the subtraction overwrites, `t = G; t -= T[i]; if ((t > 6.0f) || (G < T[i]))`:
   505 -> 280 alone. cse records the first load as equivalent to `G`'s memory; writing the difference back into that
   same variable kills the equivalence, so the second compare and the arm reload it (and the allocator gives the result
   the load's register, `sub.s $f2, $f2, $f4`, as the target has it). `t = t - T[i]` and `(t -= T[i]) > 6.0f` inside the
   test are the same. decomp-repair rule `float_global_difference_stage` (#4176) writes it as a statement expression,
   `(({ f32 __stage = G; __stage -= E; __stage; }) > K)`, which compiles the same;
2. `T[i] = G;` moved above the byte copy `r[0x2BB] = r[0x2BA];`, and the saved best's `do { } while (0)` fence around
   the `randomFloat` store dropped: 280 -> 0. Alone, from the saved best, it is 1080, because without step 1 the arm's
   `G` comes from the compare's register through `-fcse-follow-jumps`/`-fcse-skip-blocks`. The library already reaches
   this from step 1's child (`independent_statement_swap` 220, then `explicit_loop_backedge` 0).

Failed experiments that would otherwise be repeated: `*(volatile f32 *)&G` in the second compare (1125: the address is
built with `addiu`, and the arm still reuses the register); `if (A) { arm } else if (B) { arm }` and a `goto` into the
arm (both 1080, identical code: cse follows the jumps); caching `T[i]` in a local first (730, an earlier note). The
plain source with `-fno-cse-skip-blocks` added fixed the arm's reload (215) but not the second compare's. The staged
local matches under the function's own profile, so no flags were changed.

What is controlled evidence and what is one function: one function. The cse explanation (a variable's new value
removes it from the memory's equivalence class) is read from the dumps' behaviour and the source shape, not traced in
cse.c, so it is a hypothesis.
