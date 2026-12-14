---
title: A fence before a store tail and call: the first insn after it is a sched barrier
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-14
---

What the function (or case) looked like and the exact compiler and flags:

A 64-instruction KMC GCC 2.7.2 lookup (`-G0 -mips3 -mgp32 -mfp32 -O2`): a goto loop over 15 records calls a
record getter, compares two key bytes and stops on a match or an empty record, then stores the found record's
address (`arg0 + i * 0x50 + 0x168A`) and two constants into the object and calls two functions. The target's tail
is: the address chain ending `addiu $v0, $v0, 0x168a`, the first call's argument moves, `li $v1, 1`, `sw $v0, 0($s1)`,
`li $v0, 8`, `sw $v1, 8($s1)`, `jal`, `sw $v0, 4($s1)`.

The source change, and the measured result before and after (scores, the judge used):

Edits from the saved best (540, fast_judge = the app's judge), each kept:
1. The key pointer as a local set after the counter's init (`key = (u8 *) arg1 + 8;`, read `key[1]`; the first byte
   stays `arg1[8]`): the target's `addiu $s3, $s2, 8` in the prologue. `var_v1 = 0;` after the call, not before it
   (before, it crossed the call and took a saved register). One store at the join instead of m2c's two (the `sll`
   in each branch's delay slot is reorg's). 540 -> 415 with the address computed in a `do { } while (0);`.
2. `one = 1;` stored through a local (410), then prove_chain's `default_into_then` (210) and `fence_edge_in` (120).
3. 120 -> 0, three edits together: keep only the sum's variable part in the fence
   (`do { t = (i * 4 + i) * 0x10 + (s32) arg0; } while (0);`), write `p = (void *) (t + 0x168A);` as the first
   statement after it, set `one = 1;` after that line, and store `one` before `p`.

Why (sched.c, `sched_analyze`): a loop note (the fence's) is attached to the next insn, which then depends on every
earlier insn and every later insn depends on it. So the first insn after the fence is a barrier that stays first.
With the whole sum in the fence the barrier was the store of `p` (ahead of the argument moves) or `li 1`; the target's
barrier is the sum's last `addiu`. Each edit alone stayed at 120 to 215.

decomp-repair family `fence_sum_offset_barrier` emits the three together as its first child (and the partial ones).

Failed experiments that would otherwise be repeated:

- Every order of the three tail stores, with and without a constant local, with the whole sum in the fence: 120 at best.
- Struct types for the object (`St *` with an `Ent ent[15]` member): no better (415 to 1210).
- The m2c `var_v0_1 = var_s0 * 4` copies in each exit: the copy becomes a global pseudo and takes `$v1` (485).
- No fence at all: the argument moves interleave the address chain and the first branch becomes `bnel` (1150).

What is controlled evidence and what is one function:

One function, matched in the app (score 0). The barrier rule is read from the compiler source; the 120 -> 0 step was
reproduced with the family's own child from the 120 source.
