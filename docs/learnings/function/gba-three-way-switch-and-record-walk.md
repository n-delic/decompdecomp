---
title: gba shared lookup in three arms is a switch, and m2c's record walk is a plain while
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

A 90-instruction GBA leaf with one call: a layer difference picks one of three map handles, then 4-byte records are
walked until a 0xFF start byte. `old_agbcc -mthumb-interwork -O2`, the function's own profile. The target's arms test
`beq case0; beq case1` and end in one shared `bl`.

The source change, and the measured result before and after (scores, the judge used):

App judge. Saved m2c best 2595: a nested `if`/`else` whose shared call read a local that one path never set. Rewritten
as `switch (difference) { case 0: ... case 1: ... default: ... }`, each arm calling the lookup into the fourth
parameter: 1955 alone. The walk written as `while ((start = p[0]) != 0xFF)` with `u8` record locals and nested `if`s:
1645 alone. Both: 0, on the first compile.

Failed experiments that would otherwise be repeated:

`prove_chain --families all` from the saved best and from the switch form stops at or above 1950. Queued as a repair
request (1798062058-9f9d).

What is controlled evidence and what is one function:

The scores are single edits of one source on one function.
