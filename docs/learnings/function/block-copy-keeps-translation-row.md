---
title: A block copy keeps a record's translation row: save three floats, copy, store them back
kind: function
compiler: SN GCC 2.8.1 -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp32
evidence: observation
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

A 38-instruction N64 leaf copies an identity matrix over an object's matrix (a four-word struct copy loop) and keeps its
translation row. The target loads the three floats with `lwc1` before the loop and stores them after it. m2c drafts that
as three self-copies after the loop (`M2C_FIELD(p, f32 *, 0x7C) = (f32) M2C_FIELD(p, f32 *, 0x7C);`), which compile to
nothing like it.

The source change, and the measured result before and after (scores, the judge used):

Read the three into locals before the loop and store the locals where the self-copies were. Under the profile above the
draft goes 600 -> 0 (app's judge); under `-mfp64`, the project's default, the same C is 30, six FP register rows
($f1..$f3 for the target's $f2, $f4, $f6). decomp-repair `block_copy_overwritten_fields_saved_restored`.

Failed experiments that would otherwise be repeated:

`double` locals (1625), `volatile` self-copy of the first field (600). `prove_chain.py --families all` from the draft
stopped at 560 at its cap of 400 judged variants before the rule existed.

What is controlled evidence and what is one function:

One function. The `-mfp32` flag is named by the diff (register rows only). The target's code alone does not name it:
the function has no float arithmetic, so `fp_fingerprints` says nothing without the diff's rows.
