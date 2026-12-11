---
title: late store constant local lui schedule
kind: finding
compiler: sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-11
---

A 152-instruction N64 display-list function (a run of ~40 command and vertex stores) built with SN GCC 2.7.2 (`sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float`). Under KMC 2.7.2 the same C scored 260 because KMC adds nops after `mflo`; under SN only one `lui` (the last command's constant 0xBB000001) sat five instructions later than the target.

Source change: `u32 c = ...` declared at the top, `c = 0xBB000001;` written right after the run's second command, and `CMD(c, 0)` at the end. Judge score 60 to 0 (byte-identical); any position from after the first or second statement onward gave 0, the constant written inline or the local set at the very top gave 60 or worse (180).

Failed: swapping the order of the two word stores of the last command (80, 520); holding the constant in a block-scope local (same 60).

Controlled evidence: one function. Library family: decomp-repair `late_store_constant_local` (PR 2970).
