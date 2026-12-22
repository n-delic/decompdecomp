---
title: A comma-call guard with a shared tail is nested ifs, negated guard first (KMC GCC 2.7.2 -g)
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags: a 39-instruction N64 2D point lookup that
picks a line pointer (from a resolved slot when a flag is set and the slot is not null, else from the record), evaluates
a point on it and copies the two words to the result. The target passes an entry parameter to the first call with an
explicit `move $a1, $s0` in its delay slot. m2c wrote `if (flag && (resolve(&out, rec, key), out != 0)) p = X; else p = Y;`.

The source change, and the measured result before and after (scores, the judge used), app judge:

- saved best (project flags, no `-g`): 1005. `-g` alone: 445.
- `if (!flag) p = Y; else { resolve(...); if (out != 0) p = X; else p = Y; }`, under `-g`: 270.
- plus the two words copied as one struct assignment (library `frame_array_block_copy`): 0.

The first step is decomp-repair's `rules/guard_call_condition_nested_else.json`.

Failed experiments that would otherwise be repeated: the positive order `if (flag) { resolve; if ... } else p = Y;`
loses the `move $a1, $s0` (160 in the struct-return spelling), as does keeping the `&&` condition (160 to 175 there). The
early-return form that copies the tail (`guard_call_condition_split`) scored 285 from this draft. Returning a two-word
struct by value, as a matched twin does, is also exact but not needed.

What is controlled evidence and what is one function: one function; why the label before the call keeps the argument
copy (jump2 deleting no-op moves) is a hypothesis.
