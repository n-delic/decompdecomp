---
name: kmc-g-sorted-insert-record-u32-key
title: a sorted insert keyed on a u32 record member, adapted from its float-keyed twin (KMC GCC 2.7.2 -O2 -g)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-23
---

A 46-instruction N64 function that inserts an index into a list sorted by a `u32` member of 0x330-byte records. Its
matched neighbour does the same with an `f32` member (`lwc1`/`c.lt.s` there, `lw`/`sltu` here). The neighbour's C with
only the record's member retyped was byte-identical at once under `-O2 -g`: 1690 (the machine draft, which had lost
the found position) -> 0. The same C under the project default `-O2` scored 160 (the epilogue's order), app's judge.

The shape, including `while (k-- > 0)` on a fresh `u32`, is in kmc-g-sorted-insert-shift-countdown.md.
This is one function.
