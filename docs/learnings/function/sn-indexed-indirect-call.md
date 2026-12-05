---
title: SN GCC keeps the symbolic index in an indirect callback load
kind: function
compiler: sn-n64-272-0001-as0004 -G0 -mips3 -O0 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-05
---

An N64 sequence reader dispatches a command through a callback table.
The target masks a byte, multiplies the result by four and prepares a
pointer argument before loading the callback. The table address uses
`lui $at,%hi(symbol)`, adds the scaled index to that register and uses
`%lo(symbol)($at)` directly in the callback load feeding `jalr`.

The saved draft scored 31492. An archived alternate at 460 used a
backward goto and differed at the branch and the scaled index. The
exact version used a short-circuit while loop and wrapped the whole
unsigned scaled operand in a GNU statement expression. Under the
matching compiler profile, the app verified score 0.

A linked ablation held the exact while loop and all other source fixed,
then removed just the statement expression. It scored 650. The two
variants both emitted the same move and shift for the index, but the
unwrapped expression materialized and added the whole table address
before the argument pointer calculation and loaded through offset zero.
Restoring the wrapper restored the symbolic load and score 0.
The expression has a single identifier read, a mask, a byte cast and
unsigned scaling. The wrapper introduces no evaluation or side effect.
The Rust repair reproduces the change for the observed target load and
indirect call shape.
