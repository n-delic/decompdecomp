---
title: Reuse the return local for a retry predicate
kind: function
compiler: SN GCC 2.8.1 (sn-n64-281) -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: controlled
date: 2026-12-06
---

A 39-instruction N64 search tries another entry if a mismatch predicate
is false and returns an error if it is true. The draft used a separate
local for the predicate and set the return local to the error before
testing it. That source compiled with the predicate in a different
register from the target and scored 15.

Use the return local for the predicate. The branch that retries jumps
back to a label where the result will be overwritten before its next
read. Assign the error only after the retry guard falls through. With the
same exact judge and compiler flags, the generated source scored 0. The
controlled replay changed only the predicate local and error assignment.

In the compiler dump for the original source, the predicate's pseudo
register preferred the result register but conflicted with the result
pseudo. The exact match verifies this one function. The Rust repair
tests a synthetic version of the rewrite and rejects paths that could
read or escape the old result before the retry overwrites it.
