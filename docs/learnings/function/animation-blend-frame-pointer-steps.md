---
title: Two-animation blend: frame pointers built in steps outrank a parameter
kind: function
compiler: sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-12
---

What the function (or case) looked like and the exact compiler and flags:

A 206-instruction N64 animation blend (SN64 gcc 2.7.2, `-G0 -mips3 -O2 -mgas -meb -mhard-float`, the function's own
profile): two animation records `a` and `b`, each with a frame pointer `indices + numBits`, then `+ offset` bytes, then
`frame * stride` elements; one loop over `a->count` entries that skips the `-1`/`-2` markers, bumps the part index on
`-3` and otherwise blends `cur` (from `a`) toward `next` (from `b`) into a 0x54-byte part record: three word
translations, three halfword angles through a helper call, and three scale halfwords guarded by a bit array. The
matched neighbour just before it in the ROM (the one-animation version) gave the types and the loop's spelling.

The target keeps `b`'s frame pointer in `$s7`, `a` in `$fp`, and spills `a`'s frame pointer, the bit array and `b`'s
index cursor (0x14, 0x1C, 0x44). The m2c-derived saved best (1800, with nested `do { } while (0)` fences and a phantom
`long long`) spilled `b`'s frame pointer as well.

The source change, and the measured result before and after (scores, the judge used):

Each row is one edit, scored by the app's own judge (`fast_judge.py`, then `compile_and_diff` for the recorded ones):

| Edit | Score |
| --- | --- |
| saved best (m2c with fences) | 1800 |
| its count test read as `u16`, its bit array read as `u8` (recorded) | 1605 |
| clean typed rewrite from the neighbour's types and loop (`switch` with `-1`, `-2`, `-3` cases, `for`) | 5288 |
| `p->hasScale = 1;` after the last scale store, as in the neighbour (`statement_slide` finds a 4105 slide too) | 4828 |
| `b`'s frame pointer built in four statements on the local (`d = idx; d += n; d = (s16 *) ((u8 *) d + off); d += f * stride;`) | 2415 |
| `a`'s frame pointer written the same way as well (recorded) | 180 |
| `a` passed as `void *arg0` and read through `Anim *a = arg0;` (exact, recorded) | 0 |

Why the steps work: global.c orders pseudos by `floor_log2 (refs) * refs / live`. Written as one expression, `b`'s frame
pointer has three references (0.095) and is spilled, `a` takes `$s7` (10 refs over 166 insns, 0.181) and `b`'s index
cursor `$fp`. Each step is one more set and one more use: nine references over 148 insns is 0.182, just above `a`, so
the frame pointer takes `$s7`, `a` falls to `$fp` and the cursor is spilled, as in the target. Only `b`'s steps (2415)
left the setup block's temporaries in other registers; with `a`'s written the same way every row but one register
matched. A parameter copy made the rest: `b`'s incoming copy (`move $t1, $a2`) appears only when `a` is a `void *`
parameter read through a typed local (`loop_params_entry_copy`, which copies every loop parameter, also reaches 0 from
the 180 state).

Library: decomp-repair `pointer_sum_steps` writes a pointer local's one-expression sum as those steps (each statement
alone, and all of them as one child). From the 4828 state without it, `prove_chain.py` took three other steps to 2979
and stopped at its 400-variant cap. With it, the chain is `pointer_sum_steps` (both pointers: 188; the 8 over 180 is
the order `bits` and `a`'s pointer are declared in), `loop_params_entry_copy` (4) and `spill_declaration_order` (0).

Failed experiments that would otherwise be repeated:

- Moving m2c's `var_a0 = i` copy (the `i / 8` bit index) below the third call, or writing `bits[i / 8] >> (i % 8)` in
  the m2c best: 3426 and 4526 (the frame shrank to 0x68).
- `b`'s pointer in three steps (`d = idx + n; ...`): 3395. Wrapping one step in `do { } while (0)` (two more weighted
  references) overshot to 11 references, above the part index (2190).
- Every order of the setup statements (frames, both pointers, the bit array) and of the `indices` initialisers: 180 or
  worse once both pointers were stepped. Typing `b` (not `a`) through a `void *` parameter: 180.

What is controlled evidence and what is one function:

One function. The priority arithmetic is read from the compiler's own `-da` dumps (`passes.py`), so the mechanism is
measured, not guessed; that the same spelling recovers other functions is untested.
