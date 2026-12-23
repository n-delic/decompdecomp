---
title: A character lookup reads a u8 copy of its parameter (KMC GCC 2.7.2 -g)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-23
---

A 46-instruction leaf mapping a character to a table word: two range tests on `(c - first) & 0xFF`, then a compare
ladder. The target does `move $v1, $a0` in the first branch's delay slot, range-tests `$a0`, and indexes and compares
through `$v1`, re-masking it in each arm.

The whole-source change: `s32 func(s32 arg0)` keeps a copy `u8 c = arg0;`. The range tests use `arg0`; the table
index `(c & 0xFF) - k` and the ladder's `temp = c & 0xFF;` use the copy. The ladder ends
`if (temp != '!') { v = 0; } else { v = D; } return v;`.

Measured (the app's judge, all with `-g`): the copy as `s32` or `u32`, with the arms using `arg0`, scored 10 (two
register rows: the arms read `$a0`); as `s32` with the arms using the copy, 10; as `char`, 135; as `u8` with the arms
using the copy, 0. A plain typed rewrite with a `u8` parameter and `>=`/`<=` range tests scored 1750.

From the unchanged machine draft, `prove_chain.py --families all` under `-g` also reached 0
(`asm_byte_table_deref_width`, `param_mask_halfword_local`, `default_into_then`); without `-g` the draft scored 1455.
