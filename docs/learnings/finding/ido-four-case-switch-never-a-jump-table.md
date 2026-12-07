---
title: The pinned IDO 7.1 never builds a jump table for a four-case switch
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: controlled
date: 2026-12-07
---

What the function (or case) looked like and the exact compiler and flags:

A 37-instruction dispatcher in an IDO-built N64 game (C++ built with IDO 7.1 NCC): `switch` on a `u8` global with
cases 16..19, each calling one function with a field of its argument. The target reads `addiu $t6,$v0,-0x10;
sltiu $at,$t6,4` and jumps through a four-word table. Flags as above.

The source change, and the measured result before and after (scores, the judge used):

None reaches the target. Written plainly (cases 16..19) the pinned IDO 7.1 emits a `beq` chain (1940, app judge).
A fifth case (`case 20: break;`) gives a table, but of five (`sltiu 5`, 185). The saved best that scored 10 had
remapped the values (`idx = g - 0x11; case -1 ... case 4:`, six entries) so that its table *size* differed by one
operand, but it calls the wrong function for most values: the jump table's data is not part of the score, so that
10 was not a near-match. It was replaced by the faithful source.

Controlled snippets (`compile_snippet.py ido-7.1`): 4 contiguous cases never give a table (any base, `int`, `u8`,
`s16`, `unsigned`, `long long` or enum selector, with or without `default`, `break` or `return`, -O1/-O2/-O3, -g);
5 contiguous cases always do (`sltiu 5`). NCC (`edgcpfe`) run directly on the same switch as C++ gives the same
`beq` chain, so the threshold is in the shared back end, not the front end.

In this game 25 functions end in an `sltiu ...,4` range check before a table; none is matched, while functions with
5-7 entry tables are. The game's own compiler build evidently tables four cases; the pinned one cannot.

Failed experiments that would otherwise be repeated:

Selector casts and local copies, `default:` arms, `return` arms, every optimisation level, IDO 5.3, NCC as C++.
Do not spend attempts on the source of a four-entry IDO table: release it with this as the blocker.

What is controlled evidence and what is one function:

The threshold (4 cases: chain, 5: table) is controlled, by snippets. That the game's compiler differs is inferred
from the one dispatcher and the 25 unmatched four-entry tables.
