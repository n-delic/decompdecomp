---
title: A current-pointer local reloaded before the shared call, and a pointer local for a record passed to two calls (-O2 -g)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-23
---

A 103-instruction actor update (KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2 -g`, the profile its matched neighbours use):
a flag test, a surface lookup `find(&node, &pos, cached)`, then a chain of checks that either update a track sample
from `node` or resample it.

Saved best 1433 (m2c draft); a typed rewrite with records and `goto` labels was 1100 under `-g`.

- `pos_ptr = &pos;` before the lookup, and `pos_ptr` passed to both calls that take `&pos`: 1100 -> 540. The target
  keeps the address in a saved register and moves it (`move $a1, $s1`); `&pos` at each call is its own `addiu`.
- `node_now = node;` before `if (!(*node_now & 0x10000))` and again at the end of that body, the shared update call
  reading `node_now`: 540 -> 0. The local takes the call's `$a0`, so the flag test loads `lw $a0` and the branch to the
  shared call needs no reload, which lets the delay slot take `move $a1, $s1`.

Failed: the update call written in both arms (`if (*node & M) update(..); else if ... else update(..);`, and the
`goto done` forms) gave 1060: jump optimisation keeps the other copy and lays the blocks out in another order. A `Point`
or `s32 [2]` buffer made no difference.

Both steps are decomp-repair rules `call_argument_address_pointer_local` and `tested_pointer_current_local_reload`
(RetroReversing/decomp-repair #4824), measured on this one function; no earlier family made a child for either.
