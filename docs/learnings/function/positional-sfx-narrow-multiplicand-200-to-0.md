---
title: positional sfx narrow multiplicand 200 to 0
kind: function
compiler: sn-n64-272-0001-as0004 -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-07
---

What the function (or case) looked like and the exact compiler and flags:

A 370-instruction N64 positional sound-effect starter (pick a bank and sound id by range, clamp a volume, scale by
distance, find a free slot in a 24-slot ring, three calls per path). Its own profile scored 1400; the closer attempt the
app kept was 200 under `sn-n64-272-0001-as0004 -G0 -mips3 -O1 -mgas -meb -mhard-float`, register rows only. Matched
under that profile (applied with `compiler_experiments` + `suggest`).

The source change, and the measured result before and after (scores, the judge used):

fast_judge under the profile above, each step on the previous:
- the clamped volume kept in the parameter's copy (`vol = arg2; ... vol = (u32) var_a0 >> 7;`), two `do { } while (0)` fences dropped: 200 -> 190.
- the position pointer tested with plain `if (p == NULL) d = 0; else d = call(...)` (no fences): parameter copy priority 0.20 -> 0.08, it takes `$s6`: 185 (with the next edit).
- the `0x3E` arm reuses the bank local (`var_s3 = segmentBTableIndex`) and the slot result local (`var_s2_2 = tryAlloc...`), its `var_a0_4` copy dropped: 170.
- m2c's per-arm `v = id << 16` and join `(v >> 16) != -1` written as one `(s16) id != -1` at the join: reorg copies the join's `sll` into each arm's `j` delay slot, so the target's per-arm `sll` is not source (210 alone, enabler).
- the `0x3E` arm's sound id through the id local (`var_s2 = D_80093756; tryAlloc(..., (s16) var_s2)`): one more ref lifts the id to `$s2`: 140.
- one `do { var_s3 = segmentDTableIndex; } while (0);` in the last arm: the bank local tied the parameter copy at 0.150 and lost; one loop-weighted ref wins it `$s3` (10). This fence is scaffolding the match relies on.
- `{ s32 cv = vol; var_a0 = cv * tab[arg0]; }`: the sign extension goes straight into the multiply operand register instead of `sll $v0; sra $a0,$v0` (10 -> 0). decomp-repair `narrow_multiplicand_wide_copy` (PR #2799); no existing family moved 10.

Failed experiments that would otherwise be repeated:

Moving the bank load after `setActiveSoundBank` (1225), `-1 != x` / `(s16)` spellings of the join test (no change),
`var_s3 == segmentBTableIndex` without casts (1321), `s16` declarations for the id/bank locals (1049), `var_a0 = vol; var_a0 *= ...` (10).

What is controlled evidence and what is one function:

One function. Priorities read from `passes.py` (global.c order) for every step; the last step is one row, measured both ways.
