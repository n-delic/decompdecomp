---
title: Stage call arguments on both paths of a guarded volatile read
kind: finding
compiler: SN GCC 2.7.2 sn-n64-272-0001 -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: controlled
date: 2026-12-05
---

A 59-instruction N64 function read a volatile flag, discarded a second volatile word only
when the flag was set, then called two routines with constant arguments. The target loaded
the flag into the second argument register. Its branch-likely delay slot set the first
argument on the no-read path. The other path read the volatile word into the first
argument register and then set the same constant there.

The saved source used the volatile flag directly in the condition, cast the guarded read
to void, and passed the constants at the calls. It scored 25. Assigning the volatile reads
to locals and setting both argument locals in each arm scored 0. The generated Rust
candidate keeps both locals unsigned and reuses the first one for the subsequent unary
call. The isolated linked judge reproduced 25 → 0, and the running app recorded the
original manual match without a profile change.

Assigning the same locals only after the join still scored 25. Both successful arms set the
same values and leave the payload read confined to the original true arm. The controlled
replay establishes the source shape for one function and does not identify the compiler pass
that chose the branch and delay slots.
