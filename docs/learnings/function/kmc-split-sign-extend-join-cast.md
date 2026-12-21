---
title: m2c's shift temporary set on both paths into a join is one narrow cast at the join (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-21
---

A 93-instruction N64 asset-name lookup (copies a name to a stack buffer, clamps a start bank to 0 and an end bank to
the bank count, binary-searches each bank's table, stores `index | bank << 10`). The saved best scored 15: three
register rows, the target's `sll $v0, $s1, 24` (in the fall-through and copied by reorg into the `bnez`'s delay slot)
and `sra $s1, $v0, 24` against ours in `$a0`.

m2c had written the start bank's sign extension split across the join, a temporary set on both paths (one of them a
comma expression inside the `||` test) and read once after it:

```c
if ((arg3 < 0) || ((var_v0 = temp_s1 << 0x18, (arg3 < ((s32) gBankIndex)) == 0))) {
    var_s3 = gBankIndex - 1;
    var_v0 = temp_s1 << 0x18;
}
var_s1 = var_v0 >> 0x18;
```

Writing it as the cast it was, once at the join (`var_s1 = (s8) temp_s1;`, the two sets dropped) was exact: 15 -> 0
from the saved best (search fences kept) and 210 -> 0 from its plain form, isolated judge (`fast_judge.py`), and the
app recorded the match. The two-set temporary is a global pseudo with two sets, which takes `$a0`; the single
conversion at the join is computed straight into the register the `sra` reads (hypothesis: not traced in
`global.c`). A clean rewrite from the target (`if (start < 0) start = 0;`, `for (i = start; i <= last; i++)`, an
early `if (found == 0) { *out = 0; return 0; }`) was exact too.

Failed: spelling only the clamp (`if (arg2 < 0) arg2 = 0;` or a ternary in place of m2c's `x & (~x >> 31)`) kept
15; the clamp idiom is not the difference. `prove_chain.py --families all` on the saved best found no improving child
of 400 judged; `narrow_shift_pair` and the other shift-pair families made no child on this shape.

One function, verified by the app. The rule `split_sign_extend_join_cast` (decomp-repair, `rules/`) writes the
change: two sets of `v = x << 24` (or `<< 16`, giving `(s16)`) with neither `v` nor `x` named between them and the
read `dst = v >> 24;`, and `v` never named after it.
