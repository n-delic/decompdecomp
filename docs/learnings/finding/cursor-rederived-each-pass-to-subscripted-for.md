---
title: cursor locals re-derived each pass back to subscripted for loops (SN GCC 2.8.1 -O2)
kind: finding
compiler: sn-n64-281 -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: observation
date: 2026-12-24
---

What the function (or case) looked like and the exact compiler and flags: an N64 leaf with two loops over one byte table,
`sn-n64-281 -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64`. The draft kept the strength-reduced addresses as
locals (`p = i + (&T[0]); do { ... p = i + (&T[0]); } while (i < N);`) and gave the second loop its own counter.

The source change, and the measured result before and after (the app's judge): from 105, three edits that only finish
together: one counter for both loops (alone 45); the first loop as a `for` with `T[i]`, `t = T[i - 1] + i` in one
statement and the table declared `u8` (with the counter: 165); the second loop's pointer locals written as `T[i]`,
`T[i + 1]` (with all: 0 once `n = T[i];` is read into a local before the sum; without that read 15, three register rows
at the loop head).

Failed experiments that would otherwise be repeated: spellings of the sum at the loop head (`*(T + i - 1)`, `(T - 1)[i]`,
`*(&T[i] - 1)`: 760), a `T` base local (830), a `?:` store (1240), a pointer local `&T[i]` in the body (210).

What is controlled evidence and what is one function: one function.
