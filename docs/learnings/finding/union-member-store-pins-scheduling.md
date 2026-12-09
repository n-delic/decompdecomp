---
title: union member store pins scheduling
kind: finding
compiler: sn-n64-281 -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: observation
date: 2026-12-09
---

What the function (or case) looked like and the exact compiler and flags:

A 559-instruction N64 collision sweep (SN GCC 2.8.1, flags above): a probe loop that calls a segment test per probe,
then rotates a motion vector and a direction vector into the hit plane's frame and bounces them. Saved best 6889,
matched by hand (app judge: matched, score 0). Two compiler facts decided most of the score:

1. A global declared as `union { s32 index; struct { u16 hi, lo; } half; }` and stored as its whole word
   (`G.index = -1`) is a structure reference, so the first scheduler kept that store ahead of the next load through
   the sweep pointer (`lw v1, 0x28(s5)`). As a plain `extern s32 G;` (the half read as `((u16 *)&G)[1]`) the store sank
   below the load as in the target, and the half read took the target's own `lui; addiu; lhu 2(t1)`. Hypothesis
   from the assembly: alias.c's fixed-scalar / varying-structure rule. decomp-repair `union_word_global_scalar` (#2853).
2. The two vector rotations shared one set of temporaries. Separate names per rotation left every temporary
   short-lived and in low registers; shared names make one pseudo per role live across both rotations, so local-alloc
   gives them late, high registers (`$f14`, `$f15`), and reload's spill register moves to `$f16` for the whole function
   (which also fixed a `mtc1 $zero` register in the probe loop far above). The target kept exactly one of the five
   roles apart. decomp-repair `repeated_run_temp_share` (#2856).

The source change, and the measured result before and after (scores, the judge used):

All scores from the app's judge (`fast_judge.py`, confirmed with `setup.py try`): signature from `signatures.py`
(`func_80235F38(hit)`), one output vector per call site (separate frame slots 0x18 and 0x28) 6889 -> 6280; `s16` result
and a local for the index 6280 -> 5160; the fraction products as their own temporaries (the saved best read
`fraction * dy` after `dy` was scaled: unfaithful) -> 4760; natural rotation block 4750; `D_8005EA5C = probe->flags`
before the segment's coordinates 3740; loop increment first 3680; hit record fields read by index 2255;
three-address rotation plus statement-order hill climb 1365; plain word global 1245; shared rotation temporaries
1145; statement order (`dx, dy, dz`) 495; `local_index_inline` (the first rotation's `mz` written inline) 0.

Failed experiments that would otherwise be repeated:

Permuting the loop-head statements (120 orders) never moved the `-1` store below the count load: only the plain
global did. Simulated annealing over the three-address rotation found nothing below the hill climb; statements written
in the target's final instruction order scored worse (2905): sched2 reorders after allocation, so the target's order
is not the source order. Splitting `dy * cosPitch` into its own statement to schedule it earlier: 495 -> 1885.

What is controlled evidence and what is one function:

One function. Both families were checked by running them on the seeds before the edit: their children are
byte-identical to the judged hand edits (1245, 495). The alias explanation is a hypothesis, not read in alias.c.
