---
title: kmc gcc s32 parameter behind byte record
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-22
---

A 25-instruction N64 model loader: two calls store their results, then `slot`, `slot + 6` and `slot + 12` are stored
as bytes. The saved best (260) had wrapped the second parameter in a one-byte record (`__repair_sbv_arg1 arg1`,
read as `arg1.v`); it scored 100 under `-g`. The target copies `$a1` whole into a saved register and stores its low
byte with no `sll`/`sra`: the parameter is `s32`.

Measured with the app's judge: the record under `-g` 100, `s32` under `-g` 0 (matched); `s32` without `-g` 160; `u8`
under `-g` 300; `s8` under `-g` 300. decomp-repair `byte_record_parameter_plain` now writes the `s32` form
(RetroReversing/decomp-repair#4510); the `-g` profile is the one its matched neighbours use.

One function; the `-g` neighbour habit is seen across many in this game.
