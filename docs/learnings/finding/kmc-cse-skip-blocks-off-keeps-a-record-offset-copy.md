---
title: kmc cse skip blocks off keeps a record offset copy across a flag test
kind: finding
compiler: gcc-2.7.2-kmc -O2 -g -G0 -mips3 with -fno-cse-skip-blocks
evidence: verified
date: 2026-12-23
---

A 90-instruction table-driven callback dispatcher: a 16-byte record `{ s32 id; fn; u8 arg, flags, limit, pad; u32 count; }`
found by a `for` loop, two flag tests, then an indirect call. The target computes the record offset once (`sll $s0,$a3,4`)
and copies it (`move $v1,$s0`) in the delay slot of the `flags & 4` branch; the limit test reads through the copy and the
call block through `$s0`.

With cse's skip-blocks on (the `-O2` default), the pass walks past the short guarded `return` and replaces the copy's uses
with the original, so the `move` disappears: the closest source stayed at 20 (the two offset registers exchanged) over several
thousand spellings. With `-fno-cse-skip-blocks`, `off = i; off <<= 4; n = off;`, the limit reads through `off` and the
call through `n` judged 0; `off = i * 16` was 35 there.

From a typed record rewrite, `prove_chain` under the flag reaches 0 by itself: `nested_branch_condition`,
`record_offset_view_run`, `arm_copy_chain`, `local_weight_ladder`. Without the flag the same families stop at 20. So when a
`-g` function is left with a `move` of an offset or address after a short guarded `return`, try the flag before respelling.

One function.
