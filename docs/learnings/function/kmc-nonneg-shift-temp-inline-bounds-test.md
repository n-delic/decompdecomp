---
title: a branchless bounds test's (u32) ~x >> 0x1F temporary is an inline (x >= 0) (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 21-instruction N64 callback dispatch, `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2`: if a function-pointer table
is set, and the index is in `0 <= i < count`, call `table[i](-1, -1)`. The target tests the bounds without a branch
between them: `nor $v0,$zero,$a0; srl $v0,$v0,31; slt $v1,$a0,$v1; and $v1,$v1,$v0; beqz $v1`. m2c wrote the sign test
as a local read once by the next statement:

```c
temp = (u32) ~arg0 >> 0x1F;
if ((arg0 < D_8012B7D0) & temp)
```

which compiles with two branches (`slt; beqz; srl; andi 1; beqz`), 365.

The source change, and the measured result before and after (scores, the judge used):

The sign test written inline and the assignment dropped, `if ((arg0 < D_8012B7D0) & (arg0 >= 0))`: 365 -> 0 (app's
judge through `fast_judge.py`, then `compile_and_diff`). The operand order matters: `(arg0 >= 0) & (arg0 < D)` is 10;
the call through a typed table (`void (**T)(s32, s32)`, `T[i](-1, -1)`) or m2c's cast spelling are the same bytes.
decomp-repair rule `nonneg_shift_test_inline` (PR #4141) offers the rewrite.

Failed experiments that would otherwise be repeated:

- `temp = arg0 >= 0;` kept as a local: 525.
- The shift inlined unchanged, `& ((u32) ~arg0 >> 0x1F)`: 540.
- `arg0 >= 0 && arg0 < D`: 540; the whole guard as one `&&` chain: 785.

What is controlled evidence and what is one function:

One function. The library at the time (decomp-repair main 6ef63ac) gave 49 children on the saved best and none
improved on 365; `prove_chain --families all` stopped at 365.
