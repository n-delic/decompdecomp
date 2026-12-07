---
title: float locals in place sprite handler
kind: function
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-06
---

A 172-instruction N64 sprite-sequence input handler (four callee-saved floats, calls to a slot spawner, a sine helper and a sound-volume setter). Built with `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g`; the app had it at 2005 under the same flags without `-g` (12 of 12 nearest matched neighbours use `-g`; the target's `nop` after compares and unfilled `jr $ra` slot say the same).

The m2c draft scored 375 under `-g`. Exact (0, byte-identical, `fast_judge --replace-flags`, then `suggest` with the full flags) after these edits, in order: the `else if` arm assigns `var_fv1 = -1.0f` before `var_fs1 = 1.5707963f` (375 -> 275 together with the next); `-(v * K)` written `v2 = v * K; v2 = -v2;` so the product lands in the result's register; `d = (s * g); d /= 2.0f; s = d;` written `s = s * g; d = s / 2.0f; s = d;` (275 -> 15 with the third); `t = 3.14..; t -= ((1.57.. - d)); if (..) d = X - t; else d = t + X;` written as `d = 1.57.. - d; d = 3.14.. - d;` with the arms reading `d` (the temporary and the local share one register in the target; a distinct `t = 3.14.. - d` was worse, 415).

The library's chain (`prove_chain --families all`, 1500 judged variants) went 375 -> 35 and never produced the in-place forms; with the first two applied by hand it stopped at 15 because the merged temporary was never offered. They are now the declarative rule `float_inplace_stage` in decomp-repair (three sites, one combined child plus one child per site).

Failed experiments: `temp = K1 - d` instead of the in-place update (415); no scaffolding is used in the final source.

Controlled evidence: the rule's unit test reproduces the three rewrites on a generic source. The match itself is one function.
