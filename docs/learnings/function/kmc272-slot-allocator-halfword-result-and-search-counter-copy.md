---
title: A slot allocator's s16 result and callee prototype together, then the search counter copied out of the loop (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

An N64 slot allocator of 104 instructions, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2` (the function's own profile,
unchanged). It searches a table of 0x38-byte records for a free one (`used == 0xFFFF`), grows the record count and its
high-water mark, fills the record (a dozen stores indexed by the slot, then a two-halfword `-1` fill loop stepping back),
calls a linking helper with the slot and two `s16` parameters and returns the slot. The target keeps the search counter
in `$t0` (never across the call), copies it into `$s0` after the high-water update (`addu $s0, $t0, $zero`), reuses
`$t0` for the fill loop's counter, and sign-extends `$s0` in place (`sll $s0, $s0, 16; sra $s0, $s0, 16`) just before
it is both `$a0` of the call and `$v0` on return. The saved best (2317) had the search as m2c's guarded `do`/`while`
and a frame 8 bytes too small.

The source change, and the measured result before and after (scores, the judge used):

All scores are the app's judge (`fast_judge.py`, the same score `compile_and_diff` gave).
- The guarded `do { } while` search as `for (i = 0; i < gCount; i++) { if (t[i].used == 0xFFFF) break; }`: the frame
  came right with it (the library's chain finds this itself: 2317 -> 355 with a constant local).
- The function's return type and the callee's prototype both `s16` (the callee's matched C takes `s16, s16, s16`;
  the callers keep the result in `s16`): 355 -> 150. Alone each is worse: the prototype 455, the return type 655.
  GCC extends the value once for the argument and the result together; with either half a word, the extension moves.
  decomp-repair rule `saved_halfword_result_return` (#4326) offers both as one child.
- `slot = i;` after the high-water update with every later use renamed, and the fill loop counting with the dead
  `i` (`i = 1; do { ...; i--; } while (i >= 0);`) instead of its own `k`: 150 -> 0. The copy alone stays 150 (cse
  folds it back into `i`, which then lives across the call and takes `$s0` for the whole search); the counter reuse
  alone is not offered. With the copy in place, `cfg_integer_lifetimes` makes the reuse step and it is exact.
  The match also keeps `neg_1 = -1;` as a local for the fill value (`loop_literal_local`; without it 120).
  The copy-and-rename is on the repair list (`search_counter_exit_copy`, 1797938437-f085).

Failed experiments that would otherwise be repeated:

- `s16 slot = i;` (a narrow copy): 860, the extension comes at the copy and every store index is extended.
- The copy placed right after the loop, or the two count updates written on `slot`: 600 each, the same as no copy
  (all with the `s16` pair, before the `neg_1` local was in).
- A `while` loop for the search instead of the `for`: 600, the same as the `for`.
- The previous agent's notes: a pointer walk (`p++`) for the search was worse (3485); a `volatile` local did not change
  the frame.

What is controlled evidence and what is one function:

One function. The `s16` pair and the copy split were each measured alone and together from the same seeds; the
compiler reasons (cse folding the copy, one extension shared by argument and result) are hypotheses read from the
output, not from the compiler's source.
