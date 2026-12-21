---
title: An element pointer local puts the index shift before the array's base; the subscript at each use puts the base first (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

A 45-instruction N64 sound routine (KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2`) that clamps a voice's state
(`if (states[idx] >= 9) states[idx] = 0;`), fills four per-voice tables at `idx` and passes the state to a call.
The target's entry is `andi $t0,$a3,0xffff; lui $v1,%hi(states); addiu $v1,$v1,%lo(states); sll $v0,$t0,1;
addu $a0,$v0,$v1`: the base's `la` before the index's shift. The saved best (60) read the state through a pointer
local, `s16 *p; p = &states[idx]; if (*p >= 9) *p = 0; ... call(*p, voice);`, and had the shift first: one
reordered pair, every register right.

The source change, and the measured result before and after (scores, the judge used):

1. The pointer local written back as the subscript at each of its three uses (`states[idx]`), its declaration and
   assignment dropped: 60 -> 20. The `la` now comes first, but `$v0`/`$v1` are swapped (`addu $a0,$v1,$v0`).
2. The parameter overwrite the saved best carried (`arg2 = arg2_in; arg2_in = 0;`, a search's scaffolding) dropped:
   20 -> 0. Plain C with the parameter used directly (no copy, no pointer) is also 0.

Each alone from the saved best: step 1 gives 20, step 2 gives 215 (with the pointer kept, the swap goes the other
way and the order stays wrong). Judged with the app's standalone judge (`fast_judge.py`), confirmed by the app.

Library: decomp-repair `indexed_element_pointer_inline` makes step 1 since its `*p` support (the pinned 0.6.716
returns no child for this source; 0.6.1123 does), and `entry_parameter_copy` or `split_integer_lifetime` make step
2: the chain reaches 0 once the pin moves.

Failed experiments that would otherwise be repeated:

- Keeping the pointer and reordering around it (base assigned first: `p = states; p += idx;`, `&p[idx]`,
  a separate `base` local): 420-440; the base takes `$a0` and every later register moves.
- Spelling the pointer's address (`idx + states`, `(s16 *)((u8 *) states + idx * 2)`, the `lo = arg2` copy before
  or after it): 60, unchanged.
- `prove_chain.py --families all` from the saved best under the pinned library: nothing in 400 judged children.

What is controlled evidence and what is one function:

One function. The reading that RTL order decides it (with the pointer, the address sum is expanded once for the
assignment, shift first, and the scheduler keeps that order on a priority tie; with the subscript at each use cse
shares a base register set up earlier) is a hypothesis, not checked in the dumps.
