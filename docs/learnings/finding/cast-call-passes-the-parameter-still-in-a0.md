---
title: a table call m2c gave no argument passes the parameter still in $a0
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-22
---

A 15-instruction N64 handler dispatch: `lw $v1, 0x438($a0); sll $v0, $v1, 1; ...; lw $v0, %lo(table)($at); jalr $v0`.
m2c wrote `((void (*)()) *(...))();`.

The source passes the object on: `table[v->mode].handler(v);`. With `-g` added, the judge went 35 -> 0 from the draft
with `(arg0)` alone. Without the argument, ours loads the index into `$v0` and steps `$v1`, the reverse of the target.
The spelling of the table access (raw offset, word array or 0x18-byte record) did not matter once `arg0` was passed.

Failed, all 35 under `-g` with no argument: a function pointer local, an index local, an element pointer local, a
returned result. Without `-g` the exact source scores 160.

One function; decomp-repair rule `cast_call_parameter_passthrough` (#4485) makes the step.
