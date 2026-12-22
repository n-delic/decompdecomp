---
title: A volatile value cast is no volatile read; a guard return is how a predecessor reads again (IDO -O1)
kind: finding
compiler: IDO 5.3 -O1 -mips1
evidence: controlled
date: 2026-12-22
---

Exact compiler and flags: ido-5.3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul (an N64 game).

A joined predecessor-context unit declared a global `s32` while one matched file had declared it `volatile s32`, and
wrote that file's reads as `((volatile s32) D)`. The cast is of a value, so IDO kept the value in its register: the
predecessor was 196 bytes instead of 204 and the entry after it scored 200 instead of 0. Declaring it without
`volatile` and writing the file's closing `if (D != 0) { .. }` as `if (D == 0) { return; } { .. }` restored the reload
(the label after the return) and both units using it scored 0 with the app's judge-worker.

Failed: `volatile` for every file (another predecessor grew, 200); `(*(volatile s32 *)&D)` at the reads of the
predecessor (208 bytes, one address register too many, 100).

Controlled: one game's chain of predecessors. The guard return is not claimed for other shapes.
