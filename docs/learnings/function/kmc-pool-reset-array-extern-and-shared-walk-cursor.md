---
title: A pool reset's scalar extern whose address is taken is an array, and its walk cursor is the earlier list walk's variable
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

## Symptom

A 44-instruction N64 node-pool reset (KMC GCC 2.7.2): it walks the active list calling a recycle function on each node,
clears a buffer with `memset`, then links 100 records of 0x20 bytes (`prev = p - 1`, `next = p + 1`, two fields cleared),
and finally clears the first record's `prev` and the last record's `next` and points the free-list head at the pool. The
m2c best stood at 315 after 30 attempts. Two kinds of row differed:

- the first record's `prev` cleared through an absolute `lui $at; sw $zero, %lo(POOL)($at)`, where the target stores
  through the register that already holds the pool's address (`lui $v0; addiu $v0` then `sw $zero, 0($v0)` and
  `sw $v0, %lo(gFreeNodeList)($at)`);
- 13 register rows in the link loop: the target has the cursor in `$a0` and the counter in `$v1`; ours had them the
  other way round.

## Fix

1. m2c declared the pool as one scalar, `extern M2C_UNK *POOL;`, with `var = &POOL;`, `POOL = NULL;` and
   `gFreeNodeList = &POOL;`. Declared as the array it is (`extern M2C_UNK *POOL[];`, `&POOL` written `POOL`, the store
   `POOL[0] = NULL`), the address is one value and the store goes through it: 315 -> 65. Casts on the scalar
   (`(&POOL)[0] = NULL`, `*(M2C_UNK **) &POOL = NULL`, `*&POOL = NULL`) change nothing (250 on the merged state).
2. m2c's `void *var_a0` (the list walk, passed to the call) and `M2C_UNK *var_a0_2` (the pool walk) are one variable:
   delete `void *var_a0;` and rename its uses to `var_a0_2`. One pseudo for both walks keeps the call argument's `$a0`
   for the pool cursor: 65 -> 0 (alone on the saved best: 315 -> 250).

The typed form written from the target (a `Node` record with `prev`, `next`, a word at 8 and a byte at 0x1C, the pool
`extern Node POOL[100]`, `POOL[0].prev = NULL; POOL[99].next = NULL;`) scored 65 with a separate cursor `p` and 0 with the
list-walk variable `n` reused for the pool walk. Indexing the pool by the counter (`POOL[i].prev = &POOL[i - 1]`) is far
worse (2810): the original walked a pointer.

## Library

- `address_indexed_global` makes step 1 only for `(&sym)[i]` uses and declines a symbol with any plain `&sym`; repair
  request 1797908715-146f asks it to take plain `&sym` uses too.
- `pointer_local_reuse` (pointer_pair_repairs `reuse`) makes step 2 when the two locals' types agree (it gives 0 on the
  typed source), but skips `void *` beside `T *`; repair request 1797908793-1b6d asks it to pair them, keeping `T *`.
- `prove_chain --families all --max-judged 0` from the saved best: no child of 1030 improves on 315 (library 0.6.716),
  and the current build (0.6.1126) proposes 124 children, none below 315.

## Evidence

Every score is the app's judge (`fast_judge.py`, the function's own profile), and the final source was accepted by the
app as byte-identical. One function; the edits were measured alone and together.
