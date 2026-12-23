---
title: a copy between two retry labels keeps two identical back edges from being cross-jumped
kind: finding
compiler: gcc-2.7.2-kmc
evidence: verified
date: 2026-12-23
---

An N64 racing game's 110-instruction list builder (KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2 -g). Two scans each end
in the same `lw a0; move a1; j retry; addiu s2,1`, kept as two runs in the target; with one `retry:` label jump2
cross-jumps them into one (605 in the app's judge).

Splitting the label, `x_in = V; in: x = x_in; retry: f(x, r);`, with the first back edge setting `x_in` and going to
`in` and the second setting `x` and going to `retry`, gives 0. The copy is allocated to the call's register and emits
nothing, so the two runs assemble the same but differ when jump2 compares them. It is scaffolding: which spelling the
game's source had is not known. Repair: decomp-repair `retry_label_split_copy`.

Failed, all still merged: every order of the three statements in either run (best 60, two rows), `do {} while (0)`,
comma forms, `loop:` and `loop2:` labels with nothing between them, `for (;;)` and `do` wrappers around the call.

Also needed: the inner loop's row held in a local (`list = T[i];`, read as `list[j]` and `list[0]`, 1200 -> 605) and a
signed counter shared by all the loops (1400 -> 1200).
