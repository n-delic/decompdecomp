---
title: A list drain: the advance call is saved before the node is used (KMC 2.7.2 -g)
kind: function
compiler: KMC GCC 2.7.2 -O2 -g
evidence: verified
date: 2026-12-22
---

A 45-instruction N64 function that moves every node of a list to a free pool in a loop, then unlinks its owner from
two more lists. KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`, saved with `-g` added.

The loop's body: the draft had `temp = node; node = advance(owner, node); append(&pool, temp);`. The target passes the
old node to `append` from the saved register and copies the advance call's result into it in `append`'s delay slot
(`move $a1, $s0` then `jal`, `move $s0, $v0`), which is `next = advance(owner, node); append(&pool, node); node = next;`.

Measured with the app's judge (`fast_judge.py`): draft 220 under `-O2`, 60 with `-g` alone; the reorder alone 160 under
`-O2`; both together 0 (exact). The last rows under `-O2` were the unfilled `jr $ra` slot, which `-g` gives.

`for (node = first; node != 0; node = next)` in place of the guarded loop scored 871 (711 with `-g`): do not use it.

One function. decomp-repair `linked_list_unlink_advance_order` offers the reorder (its call-advance site).
