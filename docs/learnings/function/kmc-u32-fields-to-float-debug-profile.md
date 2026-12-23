---
title: u32 members converted to float, under -g (KMC GCC 2.7.2)
kind: function
compiler: KMC GCC 2.7.2 -O2 -g
evidence: verified
date: 2026-12-23
---

A 96-instruction sound slot retarget: a counted `do` over 0x48-byte records, three record words converted to
float with `cvt.d.w`, `bgez`, `add.d` of the 2^32 constant read with `ldc1`, then `cvt.s.d`. KMC GCC 2.7.2
`-G0 -mips3 -mgp32 -mfp32 -O2 -g`, the profile the matched neighbours use.

The source change: the two words are `u32` members, converted where they are used (`(f32) e->ival`), in place of
m2c's `temp = p->f; a = (f64) temp; if (temp < 0) a += D_...;` spread around the other statements. A typed rewrite
with `u32` members was 0 at the first compile under `-g` (app judge, `compiler_experiments`); the saved best was
1260 under the project default, 900 under `-g`.

From the saved best the library rule `unsigned_ladder_field_use_inline` (decomp-repair #4760) gives 150 and
`allocation_lever` then 0 (`fast_judge`, `prove_chain`).

Failed on the way: folding each ladder to `(f64) (u32) temp` alone scores 2080 while the temporaries stay, so a
greedy search does not take it.

This is one function: the rule's shape (two fields' difference and a third value) is not evidence for others.
