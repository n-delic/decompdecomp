---
title: Reusing one local for unrelated temporaries settles register-only rows under old_agbcc
kind: finding
compiler: old_agbcc -mthumb-interwork -O2
evidence: observation
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags: small GBA functions under
`old_agbcc -mthumb-interwork` whose instructions were the target's and whose registers were not: a byte flag test and
set, or a heap-handle resolve followed by flag tests and a callback store.

The source change, and the measured result before and after (the app's judge):

- A 22-instruction flag setter: two `u32` locals, each reused for the member pointer, the store constants, the zero
  and the read-modify-written byte. 210 with named record pointers, 0 (`-O2` and `-O1`).
- A 48-instruction state check: one `u32` for the handle's slot, the handle and a second object, another for the base
  word, the resolved record and the masks; a copy of the parameter for one of the two callback stores. 410 -> 10 at
  `-O2`; exact with `-fno-expensive-optimizations` for that function (it keeps the halfword load in the handle's
  register).
- A 43-instruction step function: the three constants of consecutive member stores named as block locals, the
  callback first, took the rows that differed from 225 to 10.

A local set more than once, or used in more than one block, is allocated by the global allocator, which keeps clear
of a register another live pseudo prefers (the parameter's `r0`); single-use temporaries are placed first by the local
allocator. That explanation comes from `-dl -dg` dumps of these cases and is not isolated by a controlled test.

Failed experiments that would otherwise be repeated: on a 24-instruction resolve-and-set leaf and a 40-instruction one,
reused locals did not move the parameter out of the copy register (270 and 790 stayed). On a 29-instruction one the
resolved value and the base stayed swapped (880). Repair request on the machine's list: 1798032566-88db.
