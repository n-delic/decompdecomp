---
title: an IDO -O1 bit reader's refill byte as one post-increment store, with a plain do-while test
kind: function
compiler: ido-5.3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-16
---

What the function looked like: a 53-instruction N64 bit reader (`s32 f(void *state, s32 n)`) with an 8-byte frame
(the result accumulates in `0x4($sp)`). The loop refills one byte from `state->data[state->pos]` into
`state->cur` and sets `state->count = 8`. The saved best had held at 35 for over 500 agent trials: every instruction
right, seven register rows. The byte sat in `$a2` (ours) where the target has `$t8`, the constant 8 in `$t8` where the
target has `$t1`, and the loop test was `slt $t0; bnez $t0` where the target branches on `slt $at; bnez $at`.

The saved best spelled the refill as m2c does, with a `register u8 temp_t8` local:

```c
temp_t8 = *((u8 *) (DATA + POS));
COUNT = 8;
POS = (s32) (POS + 1);
CUR = (s32) temp_t8;
...
while ((COUNT < arg1) != 0);
```

Under IDO -O1 a `register` local gets a home of its own (`$a2`, the free argument register of this leaf); a plain local
gets a stack slot (930, the byte spilled to `3($sp)`). The original keeps the byte in an expression temporary, so it
was one statement. The source change (app judge, `compile_and_diff`):

1. `CUR = *((u8 *) (DATA + (POS)++));` in place of the temporary's set, before `COUNT = 8;`, the increment and the
   later store dropped with the `register u8` declaration: 35 -> 105 alone (the byte in `$t8`, but the loop test then
   takes `$t2` and every later temporary moves one up).
2. `while (COUNT < arg1);` without m2c's `!= 0`: 35 -> 125 alone (an earlier agent's measurement), and with 1: exact.

Each edit alone is worse; together they match, so decomp-repair `byte_temp_postinc_store` offers the fold, the fold with
the plain loop test as one child, and the plain test alone. The library's 87 children of the saved best had neither
edit, and prove_chain judged all 208 children of the pinned library without a step.

Failed experiments that would otherwise be repeated (all from earlier agents' notes on this function): the byte stored
straight into `CUR` with the increment kept as its own statement (340, 775); plain `u8`/`s32` temporaries (930/1020);
`register u8 temp_t8 = 0` (235); a typed record with `u8 *data` (45); declaration order temp-before-result (95); an
extra local before the temporary (43, 243: the frame grows to 0x10); `do { } while (0)` and `if (1)` wrappers (no change).

What is controlled evidence and what is one function: one function, exact in the app. The register reading (the
`register` local's home, the expression temporary across the increment) is a hypothesis from the measured bytes; IDO has
no source to read.
