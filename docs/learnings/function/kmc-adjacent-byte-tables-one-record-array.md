---
title: Adjacent byte tables read at one stride are one record array: separate arrays let the scheduler hoist a load over a store
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

## Symptom

An 86-instruction N64 slot initialiser (a racing game): it resets a 24-byte record, then either stores a given pointer,
allocates a pool block, or searches earlier slots for one whose key byte matches and copies that slot's pointer and two
bytes. m2c drafted the key and the two bytes as three `extern u8` tables at consecutive addresses (`D_X`, `D_X+1`,
`D_X+2`), read through a byte offset stepped by 7 beside the counter (`D_X[off]`, `D_X+1[arg0 * 7]`). The saved best
stood at 2598 after 17 attempts. In the target, the copy is load, store, load, store, with `%lo` of each symbol and no
pointer register for the tables:

```
lbu $v1, %lo(D_X+1)($v1)   sb $v1, %lo(D_X+1)($at)
lbu $v1, %lo(D_X+2)($v1)   sb $v1, %lo(D_X+2)($at)
```

## Source change and measured result

```c
/* m2c: three tables */
extern u8 D_X[]; extern u8 D_X1[]; extern u8 D_X2[];
if (D_X[off] == key) { ...; D_X1[arg0 * 7] = D_X1[off]; D_X2[arg0 * 7] = D_X2[off]; return; }

/* 0: one 7-byte record, named after the lowest symbol (or a byte lower, with the members one further on) */
typedef struct { u8 m0, m1, m2, pad[4]; } Rec7;
extern Rec7 D_X[];
if (D_X[i].m0 == key) { ...; D_X[arg0].m1 = D_X[i].m1; D_X[arg0].m2 = D_X[i].m2; return; }
```

Isolated judge (the app's judge-worker), then confirmed by the app:

| state | score |
|---|---|
| saved best | 2598 |
| `if (free < 0x200U) { search } else { allocate }` (decomp-repair `branch_orientation`) | 1023 |
| + one record over the three tables (offset local dropped) | 108 |
| + m2c's `i = 0; if (n > 0) do { } while` as `for` (`guarded_do_while_for`) | 0 |
| saved best + record only | 1983 |

## Failed experiments that would otherwise be repeated

- One record array per table, `extern struct { u8 b[7]; } D_X1[];` or `linear_subscript_view`'s `u8 D_X1[][7]`: 605.
  With separate objects the scheduler knows the store to `D_X1[arg0]` cannot alias the load of `D_X2[i]` and hoists that
  load above the store; members of one array may alias, so the target's order stays.
- The record through a cast at each use, `((struct { u8 b[7]; } *) D_X1)[i].b[0]`: 2220 (the table's address goes to
  a register).
- `for (i = 0, j = 0; ...; i++, j += 7)` with the byte offset kept: 1260; `D_X[i * 7]` on the plain tables: 2210 (the
  loop reduces the table's address to a pointer).

## What is controlled evidence and what is one function

One function, every state judged in the app's isolated judge and the match recorded by the app. The aliasing reason is
read from the rows (the only 605 rows are the hoisted `D_X2` load), not traced in `sched.c`: a hypothesis. The merge is
repair request 1797943383-c3de (an extension of `linear_subscript_view`/`indexed_symbol_records`: a JSON rule cannot
compute two symbols' address difference).
