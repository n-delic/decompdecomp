---
title: SN 2.8.1 split threshold guard wants one shared return
kind: function
compiler: sn-n64-281 -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: verified
date: 2026-12-14
families: shared_return
---

What the function (or case) looked like and the exact compiler and flags:

A 44-instruction N64 allocator setup leaf (SN 2.8.1, the function's own profile above): return 1 when the size
argument is zero or the length is at most one of two limits picked by a mode flag, otherwise lay out four
aligned buffer pointers in globals and return 0. The target keeps a separate `sltu` for each limit (one path
`beqz` to the shared `return 1` and `j` into the body, the other `bnez` into the body and falling into
`return 1`), and both paths compute `arg0 + 7` before the join.

The source change, and the measured result before and after (scores, the judge used):

The saved best wrote three separate `return 1;` statements (the zero guard, then `if (flag == 0) { if (len <=
0x15DBF) return 1; } else if (len <= 0xDDBF) return 1;`). That shares one `sltu` after the limit is chosen and
scores 500 (fast_judge and the app agree): five instructions missing. Either of these is exact (0):

- one condition: `if (arg0 == 0 || (arg2 == 0 ? arg1 <= 0x15DBF : arg1 <= 0xDDBF)) return 1;`
  (or `... || (arg2 == 0 && arg1 <= 0x15DBF) || (arg2 != 0 && arg1 <= 0xDDBF)`);
- the library's `shared_return` child of the saved best: the three `return 1;` written once, the others
  `goto` it. The pinned library (v0.6.716) and decomp-repair main give the identical child, so the permuter had the
  step; its deep pass for the function was still pending after an agent saved the 500 best, so it never ran on it.

Failed experiments that would otherwise be repeated:

- A `limit` local chosen by `if`/`else` then one compare: 1630 (one compare, and chained global stores reversed).
- The nested `if`s with `goto body` exits (`if (arg0 != 0) { ... goto body; } return 1; body:`): 700.
- `if (arg2 == 0) { if (arg1 > 0x15DBF) goto body; return 1; } if (arg1 <= 0xDDBF) return 1; body:`: 520.
- Chained assignments (`D_A = D_B = x`) for the tail: gcc stores them in the reverse order; keep two statements.

What is controlled evidence and what is one function:

One function, judged exact by the app (byte-identical linked). That one shared return block (rather than one per
guard) keeps jump.c from merging the two compares is an observation from this function, not a controlled test.
