---
title: an s32 parameter the target sign-extends from its saved home at every use is an s16 parameter
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function looked like: a 112-instruction slot-table lookup in an N64 racing game. It has three scans over a
12-byte record table (found and ready, found, free slot), then a load request for the chosen record. Its two narrow
parameters are copied to saved registers at entry (`addu $s1, $a0, $zero`, `addu $s2, $a1, $zero`) and sign-extended
again at each use from that home: `sll $v0, $s1, 16; sra $a0, $v0, 16` in each loop's preheader,
`sll $s1, $s1, 16; sra $s1, $s1, 16` before the tail, and `sll $a1, $s2, 16; sra $a1, $a1, 16` for a call's `s16`
argument. `arg1 + 0x29` stored as a byte reads the raw home.

The source change, and the measured result before and after (the app's judge, standalone `fast_judge.py`, then
`compile_and_diff`):
- m2c's draft, saved best: 2216. A typed rewrite (for/break loops over one record array declared at the table's first
  symbol, the four `char[]` symbols as its members) with `s32 arg0, s32 arg1` and `(s16)arg0` casts: 380. With
  `s32` parameters the extension happens once, the value stays in `$a0` and every register after it shifts.
- The same source with `s16 arg0, s16 arg1`: 0, recorded as matched by the app. The `(s16)` casts left in the body
  change nothing (0 with and without them).
- One at a time: `s16 arg0` alone 520 (worse), `s16 arg1` alone 170. On m2c's draft, the parameter change alone gives
  2216 -> 2017.

Why (hypothesis, consistent with every row): GCC 2.7.2 gives a `short` parameter a HImode pseudo. Every use as an
`int` is a `sign_extend` of it, so each use gets its own `sll/sra` from the parameter's home. With an `s32` parameter
and casts, cse shares one extension instead.

Decomp-repair rule `s16_parameter_extended_home` (decomp-repair #4314) proposes it. Its guard is `asm_matches` on
`addu $sN, $aK, $zero` followed later by `sll ..., $sN, 16`, and it takes only m2c's `s32 argK`. It makes one child
with every such parameter narrowed and one per parameter. A `^` lead in a signature site never matches the first
parameter, so the rule starts at `\b`. The loop structuring is repair request 1797936759-7fe2.

Failed experiments that would otherwise be repeated: none at the end. The earlier notes' clean rewrites under
`-O3 -funsigned-char` (1416-3303) were the wrong direction: the function's own `-O2` profile is right.

What is controlled evidence and what is one function: one function. The per-parameter scores (520, 170, 0) are
controlled single edits on the same source.
