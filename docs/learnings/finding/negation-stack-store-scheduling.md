---
title: Duplicate a stack store across signed negation
kind: finding
compiler: SN64 GCC 2.8.1 -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp32
evidence: controlled
date: 2026-12-01
---

A 516-instruction N64 renderer reads an extent, loads an independent angle, computes the negated extent, then calls a trigonometric helper. The target stores the positive extent before the angle load and fills the call delay slot with the negative store. The register holding the positive extent is distinct from the negation result.

With the positive extent stored only after the negation, the compiler scheduled that store in the delay slot. Add the same nonvolatile store before the angle load and keep the later store in its single-pass block. The compiler retained one positive store before the angle load and put the negative store in the delay slot with the target register. The linked ROM judge scored the candidate 62. Removing the earlier store scored 271. Removing the later store scored 562. The two positive-extent stack offsets and a late shift still differ from the target.

A separate compiler control used a local integer array, a field load and two calls. With the late store alone, the compiler put it in the first call's delay slot. With the early store alone, the negation reused its input register. With both stores, the compiler emitted one positive store before the field load and used separate registers for the negation input and result. The control reproduces the register and store-placement effects. The exact negative-store delay slot and linked scores are specific to the renderer. The compiler's reason for retaining the register distinction after eliminating the second write is a hypothesis.

Moving the duplicate past the first call worsened the renderer's match. A plain duplicate or a single-pass `for` loop tied 72 in the closest tested order, so the form of the later write mattered in this case. The Rust-only `stage_negation_stack_store` repair proposes the duplication for an unqualified local array or union member before its first access. [decomp-repair PR 2449](https://github.com/RetroReversing/decomp-repair/pull/2449)
