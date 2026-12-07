---
title: word loop struct assign
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-06
---

A 195-instruction N64 object-update function (KMC gcc 2.7.2) copied two 64-byte matrices through 4-word loops
(`lw x4; sw x4; addiu 0x10; bne`), the code gcc emits for a struct assignment of that size. The saved draft spelled
each as a labelled goto loop with m2c temporaries and sat at 2861 with every loop-shape family tried.

The source change: `Mtx64 m1 = D_global;` and `m2 = *(Mtx64 *)ptr;` (a 16-word struct), plus `f32` prototypes for the
callees (K&R declarations promoted the float arguments to double, about 2300 of the gap), `hitFlag = 0` as the first
statement, and one float local reused for `dot` and `dot / f`. Score 410 without `-g`, 150 with `-g`, 0 after the last two
edits under `-g` (judge: the app's, via `fast_judge` and `compiler_experiments`).

Failed experiments: `prove_chain --families all --max-judged 1600` from the saved draft ended at 45723.

Controlled evidence: the repair `word_loop_struct_assign` (decomp-repair) turns the loop form back into the struct
assignment and is unit-tested; one function for the match itself.
