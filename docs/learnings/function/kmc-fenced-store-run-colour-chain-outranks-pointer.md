---
title: A fenced run of record stores lets a colour chain outrank the record pointer for $s0 (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

## Symptom

A 40-instruction N64 record setter: it takes a record index, stores two halfwords and four bytes into the 84-byte
record, and passes `GPACK_RGBA5551(r, g, b, 1)` to two setter calls. The saved best stood at 420: every instruction
was right but in the wrong order. A plain rewrite with record members got the order right (330), and naming the
`r | g` half of the colour as a temporary got 95. Then only two saved registers were swapped: the target keeps the
record pointer in `$s1` and the colour in `$s0`, and ours had them the other way round.

## Why (local-alloc.c, read from the source and the `-dl` dump)

There is one basic block, so local-alloc gives both registers. It ties a pseudo to the operand that dies in the insn
that sets it, and a tied quantity's refs are summed (`qty_n_refs[sqty] += reg_n_refs[sreg]`). The record pointer's
quantity takes in the whole `idx * 0x54` chain (18 refs). The colour's `srl/andi/or/ori` chain is one quantity of 9
refs. Its priority is `floor_log2(refs) * refs / (death - birth)`, where life counts every non-note insn, and the two
were close (about 1.26 for the pointer against 1.23 for the colour). sched1 had put the `y`, `r` and `g` stores after
the colour arithmetic, which made the colour's life three insns longer than the target's.

## Source change and measured result

```c
/* 95: right order, $s0/$s1 swapped */
p->x = arg0;
p->y = arg1;
p->r = arg2;
p->g = arg3;
t = ((arg2 << 8) & 0xF800) | ((arg3 << 3) & 0x7C0);
c = (((arg4 >> 2) & 0x3E) | t) | 1;

/* 0 */
p->x = arg0;
t = ((arg2 << 8) & 0xF800) | ((arg3 << 3) & 0x7C0);
do {
p->y = arg1;
p->r = arg2;
p->g = arg3;
} while (0);
c = (((arg4 >> 2) & 0x3E) | t) | 1;
```

Isolated judge (`fast_judge`), then confirmed by the app:

| From the saved best (`M2C_FIELD` stores inside one outer fence) | score |
| --- | --- |
| saved best | 420 |
| temporary moved up after the first store, fence only around the next three stores | 180 |
| the same, with the first store (`x`) as a record member | 0 |
| the same, with every store as a record member | 0 |
| fence only around the stores, temporary not moved | 1015 |
| temporary moved, no fence | 995 |

The `x` store has to be a member (a `mem/s` store): written as `*(s16 *)((s8 *)p + 0x4C)` it scored 180, because
sched1 then orders it after the two argument byte loads from the stack. The `b`/`a` stores can stay raw offsets.

The library's `run_weight_scope` finds the fence from the 95 member form. From the saved best, the new decomp-repair
rule `fenced_store_run_temp_hoist` (#4158) gives 180, and `inferred_record_layout` then gives 0.

## Failed experiments that would otherwise be repeated

From the 95 form: declaration order (`c` before `p`), the colour as one expression in each call, `u16` colour (2415),
`(1 & 1)` alpha, the pointer through a block-local copy, `p = (ConeRec *) gConeRecords + idx` style sums (575), and
the colour computed first. All of them gave 95 or worse. A fence around the colour computation (1210), around both
calls (1915), or around the pointer and the `x..g` stores (1495) was worse. With `--families all` (400 children) and
with the field-view families plus `--combine 8`, `prove_chain` found nothing from the saved best.

## What is controlled evidence and what is one function

One function. The priority arithmetic was read from local-alloc.c and the `.lreg` dump. That sched1 is the reason the
stores move after the chain is a hypothesis from the `-dS` order, not traced pass by pass. The match relies on a
`do { } while (0)` fence around three stores: this is scaffolding, but the program it describes is faithful.
