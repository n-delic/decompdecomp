---
title: A first call's result saved in the second call's delay slot, a void callee's result passed on, and a reused loop bound
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-22
---

A 66-instruction N64 splash-screen wait (saved best 277 under the project profile, 117 with `-g` added; exact
with `-g` and the edits below, applied for this function only through a compiler_experiments trial).

The saved best was wrong C in two places that the delay slots showed:

- `jal A; ...; jal B; addu $s3, $v0` (in B's slot) saves **A's** result, not B's: `getPoolMark(); h = alloc(..)`
  had to be `h = getPoolMark(); p = (alloc(..) + 0x200) & ~0xFF;` (117 -> 57).
- `jal loadModel; ...; addu $a1, $v0; jal loadTexture`: a callee the draft declared `void` returns the second
  argument (117 -> 97 alone, 32 with the first edit).

Then `call_buffer_stale_slot_trim` (the buffer is one word, not four; 20), and m2c's guarded do-while walk whose
bound reused the texture handle's variable, written as `for (i = 0; i < count; i++) acc |= p[i] & K;` with the
`do { do { } while (c); } while (0);` fence opened in the same edit (the walk alone 20 -> 30, together 0).

A clean rewrite of the same C is exact under `-g` and 160 without it (only the `jr $ra` / stack pop order and the
trailing `nop`), so the profile was part of the answer.

decomp-repair #4521: `call_slot_prior_result_store` (second site), `call_result_into_next_argument`,
`reused_bound_cursor_walk_for`. From the saved best under `-g`: 117 -> 57 -> 32 -> 12 -> 0.

One function; the rules were checked on it and on code without the shape.
