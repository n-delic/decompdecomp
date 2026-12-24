---
title: an unsigned word scaled into a float sum, old value first (SN GCC)
kind: function
compiler: sn-n64-281 -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp32
evidence: observation
date: 2026-12-24
---

An 82-instruction N64 screen-fade update: it adds the elapsed ticks (an unsigned word) times a constant to a float
global, clamps it and draws. sn-n64-281 `-G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp32`. The saved best
(340 under the function's `-mfp64` profile, 290 under `-mfp32`: the target uses even float registers only) had m2c's
expansion, `dv = (f64) iv; if (iv < 0) { dv += BIAS; }`, and `fadeElapsed = (f32) ((dv * K) + (f64) cur);`.

The change: `fadeElapsed = (f32) ((f64) cur + ((u32) iv * K));`, with `dv` gone. Judged by the app: 290 -> 0.
`fadeElapsed += D_8009DB84 * K;` with a `u32` global is the same code.

Measured steps that do not pay off alone: the unsigned conversion in place of the expansion 590; literal constants for
the `extern f64` ones 290; the conversion with `dv` kept as a local 990 (815 with the sum commuted). Library rule:
`unsigned_scaled_sum_old_first` (RetroReversing/decomp-repair #5263), which reproduces the 0 from the saved best.

One function; no compiler source was read, so why the operand order matters is not established.
