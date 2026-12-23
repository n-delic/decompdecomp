---
title: kmc two case switch needs empty case zero
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-23
---

A state machine whose second half handles states 2 and 3 only, under `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g`: the target
has `beq` 2, then `slti` 3 and `bnez` to the end, then `beq` 3. m2c writes `if (v != 2) { if (v >= 3) { if (v != 3) return; .. } } else { .. }`.

`switch (v) { case 2: .. case 3: .. }` scored 200 (no `slti`: two cases give two `beq`s). Adding an empty `case 0: break;` or
`case 1: break;` scored 0 (`fast_judge.py`, then the app's judge). `case 4: break;` scored 880.

Controlled for one 108-instruction N64 function only. decomp-repair rule `ne_ge_ladder_empty_zero_case_switch` writes it.
