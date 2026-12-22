---
title: A guarded goto loop's pre-loop offset read through an entry copy, and m2c's result/flag join returned from each arm (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

An N64 colour-range lookup of 60 instructions, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`, an 8-byte frame in a leaf.
It reads a byte flag at `arg0 * 0x174` in a record table, picks two row indices from a global colour index (`+ 0x10`
on one side or the other), then scans `D_800E3D44` range records comparing a halfword at the same `arg0 * 0x174`
offset (`D_8016D220`) with each record's `hi`; on a hit it stores the other row's `lo` through `arg1` and returns 1,
otherwise it stores the halfword plus one and returns 0. The target reloads `D_800E3D44` every iteration and steps two
byte offsets by 8, so m2c's `goto` loop with explicit offsets is the right shape (a clean `for` over a typed
`Range D_800D4798[][5]`, as the matched neighbour that only tests the range has, scored 2045 or worse: loop.c hoists
the bound).

The saved best (m2c's draft, 155) had every instruction but two places:
- the target keeps `arg0 * 0x174` in `$t0` and copies it after the guard's branch (`blez; move $a3,$zero` then
  `move $t1, $t0`), reusing `$t0` for a loop offset; ours had the offset in `$t1` from the start;
- the miss arm loads `lh $v1, %lo(D_8016D220)($at)` (GAS's `$at` form: the load's destination is its base register),
  the `arg0 * 3` part of the multiply in `$v0`; ours had the address chain in `$v0` and `lui $v1`.

The source change, and the measured result before and after (scores, the judge used):

The app's judge standalone (`fast_judge.py`), confirmed by `compile_and_diff` (byte-identical):

1. The loop reads the offset through a copy made as the guarded block's first statement:
   `if (D_800E3D44 > 0) { off_loop = off; var_t0 = ...; loop_6: if (*(s16 *)((s8 *)&D_8016D220 + off_loop) == ...`
   155 -> 40. The copy just before `loop_6:` changes nothing (155); before the guard, 100.
2. m2c's join `var_v1 = X; var_v0 = 1; } else { block_11: var_v0 = 0; temp_t0 = load; var_v1 = temp_t0; var_v1 += 1; }
   *arg1 = var_v1; return var_v0;` written as a store and a `return` in each arm: 40 -> 225 alone. Cross-jumping merges
   the arms' `sw; jr` back into the target's shared tail. What matters is that the miss arm's load is not the shared
   join variable: with `var_v1` kept in that arm (still returning there) it stays 40; with the arm's values in locals
   of its own (or `*arg1 = load + 1;` directly) it is 225, and the next step is 0.
3. From 225 several one-line steps give 0: an empty `do { } while (0);` before `if (flag != 0)` (the submitted
   source), the library's `temporary_hoist` (`temp = arg0 * 0x174; temp_t0 = temp;`), `copy_back_set`, or
   `disjoint_local_merge` folding m2c's `var_t0` into `temp_t0` once the tail no longer reuses `temp_t0`.

Each alone: 2 and 3 without 1 are 115; 1 and 3 without 2 are 40; 3 alone 155.

Library: decomp-repair rules `guarded_goto_loop_entry_copy` (step 1) and `flag_result_join_arm_returns` (step 2, the
miss arm's values shadowed by block-locals with `__typeof__`), PR #4092; chained from the saved best with the existing
`temporary_hoist` they reach 0.

Failed experiments that would otherwise be repeated:

- Tail spellings with the join kept (struct-indexed `D_8016D220[arg0].h`, `((s16 *)&D)[arg0 * 0xBA]`, the offset in a
  fresh local, `ret = 0` before or after the load): 90 to 745, never the `$at` form.
- `temp_a3 = 0` moved into the guard, the counter split from the flag, `do { } while (0)` around the counter's step or
  its reset: 85 to 455 on the returns-per-arm state.
- `prove_chain.py --families all` on the saved best: nothing in 400 judged children.

What is controlled evidence and what is one function:

One function. The scores are the app's judge; the reasons (local-alloc ranking the miss arm's two quantities against
the global join pseudo, the copy freeing `$t0`) are read from `passes.py`/`explain_regs.py` dumps and are hypotheses
about why, not checked in the compiler's source.
