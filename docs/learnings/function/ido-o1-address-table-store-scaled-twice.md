---
title: m2c scales the index of an address table store twice
kind: function
compiler: IDO 5.3 -g3 -O1 -mips1
evidence: verified
date: 2026-12-21
---

An 85-instruction sound transfer routine stores a string's address into a global ring: `sll $t3, $t2, 2`, `sw $t1, %lo(ring)($at)`.
m2c writes `*(&ring + (index * 4)) = &text;` on a word-typed symbol, so the C shifts twice (`sll` `sll`) and stores in the wrong entry,
and every later temporary is one register round: 340.

- `ring[index] = text;` with an array of pointers: 340 -> 65. decomp-repair rule `scaled_address_store_subscript`.
- the guard `size >= p->left` loads the local first where the target loads the pointer first: `p->left <= size`, 65 -> 0
  (`relational_operand_mirror`, which finds it from there).

App's judge, IDO 5.3 and 7.1 alike. One function.
