---
title: A Deep Permuter pass probed profiles only for the saved C it started from
kind: finding
compiler: sn-n64-281 -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64 / -mfp32
evidence: observation
date: 2026-12-14
---

What the function (or case) looked like and the exact compiler and flags:

A 61-instruction N64 leaf of a bowling game that calls one setter six times with `(s32)((f32)p[1] * k)`. Its profile was
SN GCC 2.8.1 `-G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64`. The target's float code uses `$f0`, `$f2`
and `$f20` only (fp_fingerprints reads it as `-mfp32`).

The source change, and the measured result before and after (scores, the judge used):

No source change. A Deep Permuter pass probed the 120 C under `-mfp32` at its start (not exact), then its repair
rounds reached 60: twelve rows, every one `trunc.w.s`/`mfc1` through `$f1` where the target has `$f2`. That 60 C was
exact under `-mfp32` (fast_judge `--toolchain sn-n64-281 --replace-flags=...-mfp32`: 0; compiler_experiments: EXACT;
applied with `suggest(trial_id)`). The pass never probed the 60 C: `profile_probe.run` ran once, before the rounds.
deep_permuter now probes again (`_reprobe_improved`) at the end of a round when the saved C is no longer the probed
one; the probe's cache makes an unchanged C free.

Failed experiments that would otherwise be repeated:

Earlier agents probed older bests under `-mfp32` (190 -> 130, 265 -> 205) and stopped; the flip only became exact once
the C itself was right. Re-probe each improved best, not just the first.

What is controlled evidence and what is one function:

One function. The flip itself is the known fp_fingerprints case; the new fact is the pass's ordering.
