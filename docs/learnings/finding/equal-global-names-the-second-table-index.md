---
title: An index in the first table's register can be the global the test proved equal
kind: finding
compiler: SN GCC 2.7.2 (sn-n64-272-0006) -G0 -mips3 -O2
evidence: verified
date: 2026-12-21
---

A 99-instruction N64 menu loop (`sn-n64-272-0006 -G0 -mips3 -O2 -mgas -meb -mhard-float`, saved under the 0004 build). It looks for
the row of a record table whose first member equals a global (`lw $a3, 0($v0); bne $a3, $v1`), stores the loop counter to a global, and
passes a second table's entry to a call. The second index is built from the member's register (`sll $v0, $a3, 2`), so it reads as
`U[T[i][lang].id]`. The source named the global:

```c
if (T[i][lang].id == gIndex) {
    gFound = i;
    f(line[lang], "%s%s", prefix[lang], U[gIndex][lang]);
```

After an equality test GCC puts both values in one equivalence class, and here the class's register was the member's, so the global leaves
no trace in the target. (That cse.c does this is a hypothesis: no pass was dumped.)

Measured with `fast_judge.py`, everything else exact: the member read again 175 (one extra `lw`, because the store in between ends
what is known of the member, and 15 register rows), a local for the member 220 (the global's `lh` then comes after the member's `lw`),
the global 0. The app's compiler trial was exact too, and the profile was applied to this function.

The saved best was five edits away, most of them no better alone (scores under the 0006 build, from 1225): the byte sums
`(lang * 0x10) + (i * 0x50) + recs` as `T[i][lang].member` at every site 945; `base + 0x24` / `base + 0x48` as members of a global record
1287 alone, 530 with the first; the store of the counter before the call, not after it, 955 alone, 400 with the first two; the pointer
table typed 175 with those three; the global as the index 0.

Tried and worse: a pointer to the row after the call instead of the full subscript (802), byte sums in the otherwise exact source (1995).
The loop form did not matter (`for` with `break`, or `do`/`while` with `return`: both 0). Under the 0004 build the exact source is 635.

All of this is one function. Repairs asked for: the record table from two-index byte sums, `statement_hoist_over_call` for a stored local, and
a rule `equal_global_table_index`.
