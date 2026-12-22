---
title: A for counter cleared before the cursor setups above it (KMC GCC 2.7.2 -g matrix multiply)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-22
---

A 79-instruction N64 function: two doubles turned into integer angles, one call, then a 4x3 times 3x3 float matrix
multiply over three cursors set as `BASE + 12`, `+ 15`, `+ 18`. Under the function's own profile (no `-g`) the saved
best scored 320; with `-g`, the neighbours' profile, 60: two rows, the outer counter's `move $t2, $zero` after the
loop's address setups instead of before them.

The source change, on the app's judge: `j = 0;` written above the cursor setups and `for (; j < 4; j++)` (60 -> 0).
Also exact from scratch: indexed rows `BASE[12 + i]` with no cursor locals and one stepped row pointer (0).

Alone, not enough: the cursors inlined as `BASE[12 + i]` with the second row pointer kept (230); `j = 0;` above the
first statement of the whole run (230); `for_header_counter_scope` and `for_init_break_loop` children (no
improvement). The decomp-repair rule `counter_start_before_cursor_setup` writes the change.
