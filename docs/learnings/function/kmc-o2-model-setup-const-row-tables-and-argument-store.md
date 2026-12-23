---
title: A model setup's last rows were loop.c's giv order and two scheduling fences, set by const row tables, the case body's LHS-first order and a store inside a call argument (KMC GCC 2.7.2 -O2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

A 608-instruction N64 vehicle-model setup, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2` (the project's profile, unchanged).
Three `switch`es on the model kind: per case an asset lookup (the shared call tail cross-jumped), per case a float added to a
field, and inside a four-pass loop over 0x30-byte parts (a 3x3 matrix and three floats) a pair of floats read from one of
eleven 12-byte row tables. Then an alignment-tested 0x200-byte copy (`(src | dst) & 3`, an `lwl/lwr` arm and a word arm).
The saved best was m2c's draft (33760; it did not compile: `M2C_UNALIGNED32`).

The source change, and the measured result before and after (scores, the judge used):

The app's judge (`fast_judge.py`), scoring version 2:

| step | score |
|---|---|
| m2c draft | 33760 |
| typed rewrite from the target: object record (`Part head` at +4, `Part parts[4]` at +0x98, `s32 slots[5]` at +0x158 read as `s16` arguments: `lh 0x15A`), the state globals as one record, real `switch`es with each case's whole call (cross-jumping makes the target's shared tail), case bodies in the target's block order (`case 16: case 20:` last), `memcpy` for the copy | 6378 |
| the parts read as `obj->parts[i].f`, no `Part *part` local (the target addresses them off a giv of their own) | 4180 |
| case body `a = T[i].a; obj->parts[i].c = T[i].c; obj->parts[i].a = a;` | 240 |
| `f(obj->slots[1], G.entry = E, -1);` for `G.entry = E; f(obj->slots[1], G.entry, -1);` | 180 |
| case body `obj->parts[i].c = T[i].c; obj->parts[i].a = T[i].a;` with the tables `extern const Row3 T[];` | 0 |

Why each late step works:
- loop.c records the givs of a biv by prepending, `combine_givs` keeps the last-discovered giv of each class as the one it
  reduces, and the reduced givs' increments are emitted in list order. So the class whose last giv comes later in the loop body
  gets its increment first. `expand_assignment` expands the left side's address before the right side, so
  `parts[i].c = T[i].c` as the last case's first statement discovers the part giv, then the row offset `i * 12`: the row
  offset's `addiu 0xC` comes first, as in the target. Loading into a local first (`a = T[i].a;`) reverses them.
- Written plainly, the second table load is scheduled below the first part store (sched.c's `true_dependence`: a varying-address
  load against a store). `const` on the table (RTX_UNCHANGING_P) lets it move above, giving the target's
  load, load, store, store with the stores' tail cross-jumped. Each alone is worse (plain order 4120, const alone on the
  local form 240); together 0. decomp-repair `const_extern_read_table` does the `const` once the tables are typed arrays
  (4120 -> 0 in one child).
- A store written before the call is a store the other argument's load (`lh $a0, 0x15E($s3)`, through a pointer that may alias the
  global) must wait for; inside the argument list the arguments are expanded first. decomp-repair rule
  `store_into_next_call_argument` (#5021): 60 -> 0 from the const state.

Failed experiments that would otherwise be repeated:

- A struct assignment of a word-aligned record for the 0x200-byte copy: 2400 (no run-time alignment test). A byte record
  (`typedef struct { u8 b[0x200]; } Block;`) or `memcpy` both give 0.
- Both table reads into locals before both stores (`c = T[i].c; a = T[i].a; p.c = c; p.a = a;`): 410 / 350, the part giv still
  first.
- The library from the compilable draft (memcpy in place of the copy): 28965 -> 5570 by goto_arm_tail_inline, unknown32_float,
  unknown_extern_float_load, float_zero_store_word, unknown_symbol_offsets, word_symbol_array_index; stalls on m2c's four
  stepped cursors and field-split table symbols (repair request 1798032538-b30e; the cursors alone 4135).

What is controlled evidence and what is one function:

One function. The giv-order reading is from this function's `-dL` dump (the combined givs and their representatives) and
loop.c's `record_giv`/`combine_givs`, and is a hypothesis outside this case.
