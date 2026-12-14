---
title: dot projection shared dot local
kind: function
compiler: sn-n64-281 -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp32
evidence: verified
date: 2026-12-14
---

What the function (or case) looked like and the exact compiler and flags:

An 83-instruction N64 basis orthogonaliser in a bowling game: normalise vector `a`, subtract `(a.b) a` from `b`,
normalise `b`, once on a global record and once per record of a ten-entry table (stride 0xC8). Target uses only even
FP registers. The function was on `-mfp64` (saved best 180); under `-mfp32` the same best scored 200 with register
rows only.

The source change, and the measured result before and after (scores, the judge used):

Written as source, `d = a[0] * b[0] + a[1] * b[1] + a[2] * b[2]; b[k] = b[k] - d * a[k];` (components in order, no
load/product/store temporaries) with ONE dot local `d` shared by both blocks, under `-mfp32`: 0 (fast_judge, then
the app via a `compiler_experiments` trial and `suggest`). The hand source also wrote the table pass as
`p = D[i].a; f(p); ... f(p + 3);` with a struct for the global, also 0. decomp-repair family `dot_projection_fold`
(PR #3224) produces the 0 child directly from the m2c-shaped saved best.

Failed experiments that would otherwise be repeated:

Inlining only the load temporaries: 200. Sharing only the dot local: 210. Folding one block's arithmetic: 120;
both blocks folded but the table pass's stores left in m2c's reversed order with their product temporaries: 60.
prove_chain --families all from the saved best: 180 (arm_private_rename, float_local_merge).

What is controlled evidence and what is one function:

One function; the per-step scores are measured with the app's judge.
