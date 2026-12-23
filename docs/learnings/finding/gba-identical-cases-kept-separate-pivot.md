---
title: old_agbcc, two cases with the same body stay separate labels when the compare tree tests one value twice
kind: finding
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

A 74-instruction GBA object state: clear three fields, set the sprite's animation, then a choice on a state word
with the calls `f(0x1F)` for 0x6B and the default and `f(0x20)` for 0x6C and 0x6D, and a callback install and call.
The target's tree is `cmp #0x6C; beq; cmp #0x6C; bhi; cmp #0x6B; beq; b default`, and at the upper side
`cmp #0x6D; beq; b default`. old_agbcc -mthumb-interwork -O2. Saved best (m2c's if-ladder): 1940.

The source change, and the measured result before and after (scores, the judge used):

- A `switch` with `case 0x6B`, `case 0x6C`, `case 0x6D` and `default`, each its own body and `break`, the shared
  tail written once after it: 235 from the saved best, and 0 in a typed rewrite (app judge).
- The same switch with `case 0x6C: case 0x6D:` sharing one body compiles a range test (`blo`/`bhi`) instead of the
  two equality tests.
- From the 235 source, the last indirect call passing the parameter instead of m2c's alias copy of it: 0.

Failed experiments that would otherwise be repeated:

`prove_chain.py --families all` from the saved best (1940) and from the switch (235) found no improving child.
Queued as repair request 1798052712-7826.

What is controlled evidence and what is one function:

The grouped-against-separate labels difference was measured with the other edits held fixed. One function.
