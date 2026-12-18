---
title: IDO -O2 setter whose inner store address sits in $v0/$v1 is a chained assignment
kind: function
compiler: ido-5.3 -O2 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: observation
date: 2026-12-17
---

What the function (or case) looked like and the exact compiler and flags:

An 11-instruction setter in an N64 puzzle game (IDO 5.3; the project's default profile is `-O1`) storing each of its
two arguments to two globals. The target materialises the first global's address in a register and stores through
it, then stores the second with `lui $at`:

```
lui   $v0, %hi(G1); addiu $v0, $v0, %lo(G1); sw $a0, ($v0)
lui   $at, %hi(G2); lui $v1, %hi(G3); sw $a0, %lo(G2)($at)
addiu $v1, $v1, %lo(G3); sw $a1, ($v1)
lui   $at, %hi(G4); jr $ra; sw $a1, %lo(G4)($at)
```

`$v0`/`$v1` as address temporaries are uopt's registers: `-O1` code uses `$t6`, `$t7` for the same thing.

The source change, and the measured result before and after (scores, the judge used):

The saved best (`*(s32 *)&G1 = arg0; G2 = arg0; ...`, 90 under `-O1`, register and order rows only) became, under
`-O2`:

```c
G2 = G1 = arg0;
G4 = G3 = arg1;
```

App judge (`fast_judge.py`, then a `compiler_experiments` trial applied with `suggest`): `-O2`, four separate stores
570; one pair chained 315; both chained 0. The `*(s32 *)&G1` cast spelling inside the chain is also exact. The
function's profile moved to `-O2`.

Failed experiments that would otherwise be repeated:

- Under `-O1`: the chain 1075, pointer locals 635, extern arrays `G1[0]` 90 (identical to the saved best).
- Under `-O2`/`-O3`: the saved best and the array form 570 (both stores become `lui $at; sw %lo`).
- `plain_best.py`'s level check ranked `-O1` closest, because the `-O2` form needs the source change too: the two
  are each worse alone.

What is controlled evidence and what is one function:

One function. Hypothesis (IDO has no source): the assignment's value is a use of the inner store, so uopt keeps the
destination's address as an expression in a register of its own. decomp-repair `same_value_store_chain` proposes the
chain for adjacent stores of one plain value (and a child with every run chained at once); the profile half was found
by one `compiler_experiments` trial, which the permuter cannot do by itself.
