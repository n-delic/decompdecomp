---
title: A list head's %hi reused after its address was formed: the source names the global each time, no pointer local (315 -> 0)
kind: function
compiler: SN GCC 2.7.2 (sn-n64-272-0004) -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-21
---

What the function looked like: a 40-instruction N64 memory-block free. It walks a doubly linked list for an id, unlinks
the node, puts it at the front of a second list and calls two functions. The two list heads are adjacent words. The
target forms the address in a second register and later reuses the first one's %hi:

```
lui $a1, %hi(G); addiu $v0, $a1, %lo(G); lw $v1, 4($v0)
...
lw $v0, %lo(G)($a1); sw $zero, 4($v1); beqz $v0; sw $v0, 0($v1)
...
jal f; sw $v1, %lo(G)($a1)
```

The saved best had `head = (Node **)G;` with `head[1]`, `head[0]` and `f(nx, head)`, which keeps the whole address in
`$a1` and reads `lw $v0, ($a1)`.

The source change, scored by the isolated judge (the app then recorded 0 for a typed-record form of the same source):

| edit | score |
|---|---|
| the global named at every use (a two-pointer record), no local | 940 |
| that, and the call without arguments | 620 |
| the call without arguments alone | 315 |
| `n->next = head` written before `n->prev = NULL` alone | 315 |
| the global named and the stores reordered, `f(nx, &G)` kept | 325 |
| all three | 0 |

`f(nx)` is exact too, so only the base argument has to go; a matched caller of the same callee passes nothing. Builds
0004 and 0006 give the same score for every form tried.

The declaration matters as well. `G.second` of a record and `G[1]` of an array of pointers are both exact, but
`((Node **) G)[1]` is 500: the target's `lui; addiu; lw 4()` becomes one `lui; lw` of the second word.

Failed: testing the global again after storing it (`n->next = G.head; if (G.head != NULL) G.head->prev = n;`) is 300,
with a second load and a `bnel`; test the link just written, or a local holding it.

What is controlled evidence and what is one function: the table is one function under one compiler. decomp-repair
`list_head_base_local_relink` makes the three edits as one child and reaches 0 from the saved best.
