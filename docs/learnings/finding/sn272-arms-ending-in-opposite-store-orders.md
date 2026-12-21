---
title: Two arms that end in the same two stores were written in opposite orders, or cross-jumping merges them (SN GCC 2.7.2)
kind: finding
compiler: SN GCC 2.7.2 build 0006 (sn-n64-272-0006) -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags: a 110-instruction N64 menu transition step.
Two arms that reach one join each set a pointer global to a different address and then a flag word (`F |= 0xA;`). The
target keeps both tails whole (`lui; lui; lui; lhu; addiu; sw; ori; j; sh` and the same again without the `j`), and
the second arm's first `lui` (the flag word's) sits in the delay slot of the `bne` that jumps to it.

The source change, and the measured result before and after (scores, the judge used), app's judge:

1. A callee called as `f();` under a `(void)` prototype takes an `f32` in its matched C, and the target loads `$f12` from a
   pool word (`lui $at; lwc1 $f12; jal`): prototype `f(f32)` and `f(0.9f)`, 650 -> 90. The row of the next literal
   (`1.0f`), which had looked like a wrong symbol, was right as soon as the pool held its first word again.
2. First arm `F |= 0xA; P = a;`, second arm `P = b; F |= 0xA;` -> `P = a; F |= 0xA;` and `F |= 0xA; P = b;`: 90 -> 0.
   The arm that writes the flag word first is the one whose flag `lui` fills the branch's slot, so the target says which
   arm has which order.

Failed experiments that would otherwise be repeated: `P` first in both arms 845, `F` first in both 835 (equal tails, so
cross-jumping merges the `sw`, `ori` and `sh`). Either swap alone gives equal orders, so a search that moves one pair at
a time stops at 90; decomp-repair's rule `arm_tail_opposite_store_orders` swaps both arms in one child.
The function's older profile (build 0004) scored this same exact source 3960: the 3115 best had been tuned to the wrong build.

What is controlled evidence and what is one function: the four orders were judged on one function; the rest of its
source did not change between them.
