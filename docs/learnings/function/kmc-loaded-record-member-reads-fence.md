---
title: record fields read as members let a one-shot scope order the last store (KMC GCC 2.7.2 -g)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-22
---

A 121-instruction routine that reads three float fields through a record pointer re-loaded from a table slot for every
read, stores each result to its own scalar global, stores two integer constants and calls a lookup with two of the
values as `float` arguments.

The source change, measured by the app's judge: 875 (machine draft, `-O2`) to 355 (`-g`, plain reads), 120 with the
third float store written above the two constant stores, then 0 with both of these together: the reads written as
struct members (`rec->x` for `*(f32 *)(rec + 0x84)`) and a `do { } while (0)` ending just before that third store.
The remaining 120 was the constant zero's `sw` landing after the two `mfc1` argument moves instead of before them.

Failed experiments: every order of the five statements around the call (best 120), the zero store moved to every
position, comma expressions inside the call's arguments, the globals as three-float records, a local for the value.
The same `do { } while (0)` positions with the raw `*(f32 *)` casts never went below 120, and the member reads
without the scope stay at 120.

One function's evidence: that the member reference's "in struct" flag is what frees the loads from the scalar global
stores is the likely reason, not isolated with compiler dumps.
