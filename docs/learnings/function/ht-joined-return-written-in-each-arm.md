---
title: A joined result return written at the end of each arm, under -g
kind: function
compiler: KMC GCC 2.7.2 -g
evidence: observation
date: 2026-12-23
---

A 110-instruction N64 pooled-object adder (`-G0 -mips3 -mgp32 -mfp32 -O2 -g`; the default profile's best was 1200):
two guards, a lookup call, then `if (flag == 0)` adds at a descending index and `else` at an ascending count, both
returning the new entry.

Source change, from a typed rewrite (app's judge):

- guards as early returns (`if (state >= 2) return NULL; if (left <= 0) return NULL;`) instead of nested blocks:
  895 -> 285 (library `guard_return_inverted_tail_arm`);
- `return ent;` at the end of each arm and `if (flag != 0)` with the arms exchanged: 285 -> 0. Each half alone is
  worse (360 with only the returns, 605 with only the exchange). Rule `join_return_into_flipped_arms`
  (decomp-repair #4746).

With one `return ent;` after the `if`, the result is a pseudo live over the join that gets `$a2`; returned in each arm
it is computed into `$v0` and only the last store is cross-jumped.

Failed: `&pool[index--]` / `&pool[count++]` post steps (2400 and up), `ent->cell` stores through the result pointer,
a count local stored once after the join (1040).

One function: nothing here is a controlled test.
