---
title: A pointer table read through a base and an offset local puts the slot's address in the saved register
kind: finding
compiler: SN GCC 2.7.2 (sn-n64-272-0006) -G0 -mips3 -O2
evidence: verified
date: 2026-12-21
---

A 103-instruction N64 text list loop (`sn-n64-272-0006 -G0 -mips3 -O2 -mgas -meb -mhard-float`, saved under the 0004 build at 800). One
parameter indexes a table of record pointers and a table of counts beside it. The target works the slot's address out in a scratch register
(`addu $v1, $a0, $v1`, then `lw $s1, 0($v1)`), interleaved with the prologue's saves. The saved source had the parts in locals, and
its pointer local carried the slot's address first, so the sum was made in `$s1` and the save of `$s1` had to move up before it:

```c
base = TABLE; off = arg0 * 4; n = COUNTS[arg0]; p = (s32 *)(off + base); p = *(s32 **)p;    /* 950 */
p = ((s32 **) TABLE)[arg0]; n = COUNTS[arg0];                                               /* 0 */
```

Measured with `fast_judge.py` under the 0006 build: the subscript with the count still read first 60, the count moved alone 950 (no
change), both 0. A real declaration (`extern Rec *TABLE[];`) and the cast give the same score. The app's compiler trial was exact and
the profile was applied to this function. Under the 0004 build the exact source is 830, worse than the saved 800, so the wrong build
hid the fix.

The loop test: the saved source compared the count with a local set to zero just before (`zero = 0; if (n > zero) do { } while`), and that is
exact too. A plain `if (n > 0) do { } while` is 60, and `for (i = 0; i < n; i++)` is 0: the zero local was the `for`'s entry test
against its counter. Write the `for`.

Tried and worse: the records indexed by the counter instead of stepped (`p[i].a`, 405), and the table read again at each use (2701).

decomp-repair rule `word_table_base_parts_subscript` makes both edits in one child (950 -> 0 on the saved source).
