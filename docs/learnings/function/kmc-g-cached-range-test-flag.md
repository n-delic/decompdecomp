---
title: m2c's cached range-test flag and a byte slot parameter in an effect-track starter (KMC GCC 2.7.2 -g)
kind: function
compiler: KMC GCC 2.7.2 -g
evidence: verified
date: 2026-12-22
---

An 85-instruction N64 function that stops a running effect track and starts another: `-G0 -mips3 -mgp32 -mfp32 -O2 -g`,
as its matched neighbours are built. m2c's draft judges 770 under it (1090 without `-g`).

The source change, app judge: the state test as `s == 1 || s == 2` (decomp-repair `range_test_equality_pair`, 245), the
model pointer read as a word rather than a byte (`asm_byte_table_deref_width`, 45), then m2c's flag
`(v = x < K, (B))` inside the `||` and `v = x < K;` at the end of the arm written as a plain `if (x >= K)`
(rule `comma_flag_compare_inline`, 30), and last, only together, the parameter's copy dropped and the `u8` slot
parameter widened to `s32` (`parameter_copy_drop` + `narrow_widening`, 0; `prove_chain.py --combine 8`). A plain typed
rewrite was exact on its first compile.

Failed experiments: dropping the copy alone leaves 30, widening the slot alone gives 45.

One function; the rule's shape is not tested elsewhere.
