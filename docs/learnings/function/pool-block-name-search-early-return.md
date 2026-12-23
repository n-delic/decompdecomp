---
title: Variable-size pool block search by name: -g, a loop with an early return, the step split from its align
kind: function
compiler: KMC GCC 2.7.2 -O2 -g
evidence: verified
date: 2026-12-23
---

A 59-instruction N64 search over variable-size pool blocks (`lbu` type, `lhu` count, `jal strcasecmp` on a name read
into a stack record, `and` with a saved `-0x20` mask). Flags: `-G0 -mips3 -mgp32 -mfp32 -O2 -g`.

From m2c's draft (1495; 1468 with `-g`) to 0:

- `-g`: the plain profile leaves the plain typed source at 320.
- The separate `s32 sp20` and `M2C_UNK sp10` are one record the callee fills (name, then the size word); the draft
  read the word unset.
- The one-label `goto` loop is a `while (s < end)` that returns the block from inside the `if` (same source with
  `s = (s + n + 0x1F) & ~0x1F;` in one statement: 10).
- `s += n; s = (s + 0x1F) & ~0x1F;` as two statements: 0.

The library rules `unset_word_inside_passed_buffer`, `goto_one_label_shared_step_while` (decomp-repair #4836) and
`aligned_step_split`, in that order, take the draft to 0 under `-g` (975, 10, 0).
