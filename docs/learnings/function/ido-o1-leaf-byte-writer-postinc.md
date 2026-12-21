---
title: IDO -O1 leaf byte writer: fixed store offsets and scattered +1 steps are *arg0++
kind: function
compiler: IDO 5.3 -g3 -O1 -mips1
evidence: verified
date: 2026-12-21
---

A 67-instruction leaf that packs globals into five bytes and returns the advanced pointer. The target stores at `0($a0)`, `1($a0)`,
`2($a0)`, then has three `addiu $a0, $a0, 1` spread through the next expression, `sb $t0, 0($a0)`, two more steps and `sb $t6, -1($a0)`
after `move $v0, $a0`.

m2c writes those offsets and steps as they stand (`F(arg0, 0) = a; F(arg0, 1) = b; ...; arg0 += 1;`), and one step ends up on the wrong
side of a store: 200. The source is five `*arg0++ = value;` statements and `return arg0;` with a `u8 *` return: 200 -> 0 in one edit (app's judge).

- The profile matters as much: without `-g3` the same source is 160 (the last store moves into the `jr` slot).
- The assembler folds the first steps into the offsets and sinks the `addiu`s; count offset plus steps so far, not statements.

One function. The reader twin (`x = *arg0++`) is repair request 1797881942-d597, this one 1797882131-d2f4.
