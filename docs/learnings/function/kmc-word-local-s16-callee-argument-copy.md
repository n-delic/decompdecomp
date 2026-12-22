---
title: A halfword loaded into a temp and copied to a saved register is a word local passed to s16 parameters (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

An 80-instruction N64 racing-game per-frame updater, `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2`. A loop over scene
slots reads each slot's `s16` id from a record array and passes it to two callees, then indexes a byte table with it.
The m2c draft (score 115) differed only here:

```
 r lui $v0, %hi(slots)       | lui $s1, %hi(slots)
 r addu $v0, $v0, $s2        | addu $s1, $s1, $s2
 r lh $v0, %lo(slots)($v0)   | lh $s1, %lo(slots)($s1)
 < move $s1, $v0             |
```

The target loads into a block-local temp and copies the value into the saved register that carries it across the
calls.

The source change, and the measured result before and after (scores, the judge used):

Three edits, only together (the app's judge through `fast_judge.py`, confirmed by `compile_and_diff`):
- the slot local `s32` instead of m2c's `s16`;
- both callees prototyped with an `s16` parameter instead of m2c's `s32 f();` (one callee is matched with
  `s16 racerIdx`; the other's entry is `sll $a0, 16; sra $a0, 16`).

| edit | score |
| --- | --- |
| m2c draft | 115 |
| `s32` local only | 115 |
| both `s16` prototypes only (`s16` local) | 115 |
| `s32` local, `s16` prototype on the matched callee only | 115 |
| `s32` local and both `s16` prototypes | 0 |

Why (the `.combine` dump): the word user variable takes the `lh` (`sign_extend` folded into the load). Each call's
`(short) slot` conversion is a new pseudo, which combine reduces to a plain copy because the variable is already
sign-extended, and cse then uses that copy for the later reads. The copy is what lives across the calls (`$s1`) and
the variable dies at it (`$v0`): `lh $v0; move $s1, $v0`. With an `s16` local, or with unprototyped callees, one pseudo
carries the loaded value and there is no copy.

A typed record array for the slots (`gSlots[i].id`) and a clean `for` loop compile identically to m2c's byte-offset
spelling: they are not part of the fix.

Failed experiments that would otherwise be repeated:

- Seven loop-body spellings with the `s16` local (assignment inside the call, block-local, a word temp copied into it,
  the table read inline, a `do`/`while`, an `s16` counter): 115 or worse. The field as `u16`: 115.
- `prove_chain.py --families all` (400 judged) and every child of decomprepair 0.6.1123's `propose` (134 children,
  336 families): nothing below 115. `matched_integer_prototype` rewrites a matched callee's prototype but never
  widens the local in the same child, and does not reach an unmatched callee. Repair list request 1797900922-b2f0.

What is controlled evidence and what is one function:

One function. The mechanism was read from this function's combine dump, not from a controlled snippet. Found with a
32-candidate type grid (`grid.py`) over the field, local and two prototype types.
