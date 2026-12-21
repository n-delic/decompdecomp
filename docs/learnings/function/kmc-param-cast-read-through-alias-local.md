---
title: a loop load that re-casts the parameter frees its register when read through the alias local (KMC GCC 2.7.2)
kind: function
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

A 148-instruction N64 level-mask routine (KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2`): `char *p = (char *)arg0;`
at the top, a four-pass `for (i = 0; i < 4; i++)` over floats at `0x630 + i * 4` that raises an `s16 level` through
three thresholds and ORs `1 << i` into a mask, then a call and four float compares. The saved best (50) read the loop's
float as `*(f32 *)((char *)arg0 + 0x630 + i * 4)` and had every statement of the loop wrapped in one to five
`do { } while (0)` fences left by earlier searches. The diff was 10 register rows: `level` in `$t2` where the target has
`$a3`, its comparison copy in `$a3` where the target has `$a0`, and the load's `addu` off `$a0` where the target uses
`$s0` (`p`).

The source change, and the measured result before and after (scores, the judge used):

Two edits, each worse alone:

- the load through the alias: `f = *(f32 *)(p + 0x630 + i * 4);`: 50 -> 110 alone;
- every fence opened (`scaffold_strip`'s plain form): 50 -> 115 alone;
- both: 0 (fast_judge, then the app's judge: matched).

With `arg0` read in the loop, the parameter stays live in `$a0` there and global.c's first pass skips `$a0` for the
level copy (the parameter prefers it); `explain_regs.py` named that. Once the loop reads `p` (already in `$s0` for the
call), `$a0` is free, and without the fences' loop-depth weight the level copy (10 refs / 16 live) outranks the index
extension, so the copy takes `$a0` and `level` `$a3`, as in the target. The fences had been tuned for the `arg0` form,
which is why neither edit pays off alone. decomp-repair rule `param_cast_alias_local` (#4024): from the plain form it is
one step to 0; from the fenced best, it then `fence_open`.

Failed experiments that would otherwise be repeated:

- `prove_chain.py --families all` from the saved best: no child of 450 improves on 50; from the plain form it stalls at
  70 (434 children per step, no cap). No library family read the cast through the local before the rule.
- `s32 level`: 525; `s32 i`: 1295; `s32 mask`: 300; `u16 mask`: 400; `s8 level`: 50 (no change).
- `cnt = 0.0f;` in place of the saved best's `__repair_fzero` local: 315 (from the fenced best).
- Fences kept on the load (five) or on the mask updates (two or three) with the alias: 75 to 95; one fence on each
  `level = K;`: 0, two or three: 60.

What is controlled evidence and what is one function:

One function. The register explanation is read from `explain_regs.py`'s greg table for the two sources, not from
global.c's source.
