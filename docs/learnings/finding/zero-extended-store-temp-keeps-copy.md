---
title: A zero-extended 64-bit temporary keeps a register copy before a narrow store
kind: finding
compiler: SN64 GCC 2.7.2 (sn-n64-272-0001) -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-12
---

What the function (or case) looked like and the exact compiler and flags:

A 54-instruction N64 table-reset function (three setup calls, a 128-entry clear loop, a 240-byte struct copy, then a
loop over a pointer table whose non-null entries get `cur = start; count = 0;` on two `s16` members, then one call).
Profile `sn-n64-272-0001`, flags `-G0 -mips3 -O2 -mgas -meb -mhard-float` (32-bit registers: a `long long` lives in an
even/odd pair, high word in the even register). The target's copy is `lh $a1, 0($a0); move $v1, $a1; sh $v1, 4($a0)`,
with the loop counter in `$a3` because four locals are live in the body.

The rule (what decides it):

- Every one-word spelling of the temporary (`s32 v = a->start; a->cur = v;`, chains of copies, `s16`/`u16`/`u32`
  copies, a copy inside `do { } while (0)`) loses the `move`: the first cse swaps a copy `w = x` into the insn that set
  `x` when `w` is canonical (`cse.c`, the `prev_insn` swap after `make_regs_eqv` picks `w`), otherwise it substitutes
  `x` into the store; combine merges what is left; local-alloc ties a copy whose source dies in it.
- `s64 v = (u32)x;` expands the zero extension word by word inside a no-conflict block (CLOBBER, `low = x`,
  `high = 0`, a self-move with `REG_EQUAL (zero_extend:DI x)`). cse records nothing inside the block and combine does
  not combine into it, so the `move` into the low word survives and the `sh` reads the low word.
- local-alloc then ties `x` to the pair at the CLOBBER (`block_alloc`: `no_conflict_p` + `combine_regs` on the
  note's operand): `x` shares the high-word register, so the load goes to `$v0` and the high word costs one
  `move $v0, $zero`.

The source change, and the measured result before and after (scores, the judge used):

`s32 v = D_801C46A0[i]->start;` -> `s64 v = (u32)D_801C46A0[i]->start;` (the store `->cur = v` unchanged): 170 -> 140
(fast_judge, then `setup.py try`, recorded by the app). A direct `->cur = ->start` written through
`{ s64 wide = (u32)...; ->cur = wide; }`: 365 -> 140. `s64 = (s64)x` (sign extension) gives 540 (an `sra` high word),
`(u64)(u16)x` 235. The decomp-repair family `zero_extended_store_temp` proposes both rewrites.

Failed experiments that would otherwise be repeated:

- A copy fenced by `do { } while (0)` (alone, with a dead insn, with the counter increment inside, two fences): 165-170;
  cse2 does not stop at loop notes, so it substitutes the copy away after loop.c.
- Making `x` live past the loop (passing it to the final call) gives `lh $a1; move $v1, $a1` with every register
  right, but needs `x = 0` before the loop (the value is otherwise live from entry and crosses the three calls into
  `$s0`, 636): 210. Reusing `x` for the setup calls' constant arguments does not make it global (cse folds the
  constants and the sets die).
- A hand-written struct-copy loop that leaves `x` set removes the `x = 0`, but even with `goto` (no loop notes, so no
  strength reduction) the loop schedules differently from the `movstrsi` loop: 465.
- Packing `*pp` into the high word (`((u64)(u32)*pp << 32) | (u32)x`) and other two-word spellings (`<< 32 >> 32`,
  `& 0xFFFFFFFF`, `| (u32)x`, `^ 0`, `- 0`): 140 at best, 444-1275 otherwise.
- No single extra flag and no other SN64/KMC profile beats `sn-n64-272-0001` on this function.

What is controlled evidence and what is one function:

One function, observed. The mechanism (no-conflict block, tie at the CLOBBER) is read from the 2.7.2 sources and the
`-da` dumps (`.lreg`: the pair and the loaded value both in register 2). The remaining high-word `move` is the open
question: no spelling found yet keeps the copy without it.
