---
title: IDO -O2 halfword copied through $at is a one-halfword record assignment
kind: function
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 53-instruction controller-pak function in an N64 puzzle game (the inode-chain step of libultra's pak code; the
project's default profile is `-O1 -mips1`, this one is `-O2 -mips2`). It reads a table's halfword, stores it through a
pointer and tests it:

```
lhu  $at, 0x0($t1); sh $at, 0x0($s0); andi $v1, $at, 0xFFFF; slt $at, $v1, $t4
```

A loaded value in `$at` is a record copy: IDO 5.3 moves a small record through `$at`, where a scalar assignment holds
the value in a temporary (`lhu $t3; sh $t3`).

The source change, and the measured result before and after (scores, the judge used):

The near-match kept under `-O2 -mips2` (15, three register rows, stalled for several sessions) had
`v = table[p[1]] & 0xFFFF; *(u16 *) p = v; ... (v & 0xFFFF) < ...`. The app's judge (`fast_judge.py`):

| change to the near-match | score |
|---|---|
| `*(Cell *) p = ((Cell *) table)[p[1]]; v = *(u16 *) p;` with `v` read without masks, `Cell` = `struct { u16 value; }` | 0 |
| the same with no local, `*(u16 *) p` read at each test | 0 |
| the same with a union of two bytes and a halfword, as the SDK declares it | 0 |

Written directly from the SDK's shape (`*page = inode->inode_page[page->inode_t.page];` on a union) it was exact at the
first judge run, and `suggest` moved the function's profile to `-O2 -mips2`.

A second step, from m2c's own draft: `((s32) x < 0x80) == 0` gives `slti $t6; bnez $t6` where the target has
`slti $at; bnez $at`. Written `(s32) x >= 0x80`, 10 -> 0.

Failed experiments that would otherwise be repeated:

- the record copy with `(v & 0xFFFF)` left in the tests: 15 (`lhu $v0`).
- `*(Cell *) &table[p[1]]` in place of `((Cell *) table)[p[1]]`: 20, the index's registers move (`lbu $t8; lw $t0`).
- `*(u16 *) p = table[p[1]];` with no local and no record: 40.
- a word local for the value, or the mask dropped from the load only: 40 (earlier sessions).

Which decomp-repair family now does it, or what the permuter still can't do:

decomp-repair rules `halfword_cell_table_copy` (#4273: 15 -> 0, and 1882 -> 1133 on m2c's draft) and
`negated_less_than_flip` (#4278: 10 -> 0). From the draft the chain is `halfword_cell_table_copy` 1133,
`call_forwarded_arguments` 45, `assignment_at_use` 35, `mask_local_retype` 25, `comma_temporary_inline` with
`single_use_inline` 10 (one combined step, `prove_chain.py --combine 8`), `negated_less_than_flip` 0, all under the
`-O2 -mips2` profile.
