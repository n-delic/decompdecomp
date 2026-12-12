---
title: A halfword copy kept by an identical-arm guard chain (table reset, 140 -> 0)
kind: function
compiler: SN GCC 2.7.2 (sn-n64-272-0001) -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-12
---

What the function (or case) looked like and the exact compiler and flags:

A 54-instruction N64 table reset (SN GCC 2.7.2, `-G0 -mips3 -O2 -mgas -meb -mhard-float`, the project's profile, not
changed): three setup calls, a 128-slot pointer clear, a struct copy of 60 pointers, then a loop over the slots that
copies each record's `s16 start` into `s16 cur` and clears `count`. The target's loop body is
`lw $a0, 0($a2); beqz $a0; addiu $a3, $a3, 1; lh $a1, 0($a0); move $v1, $a1; sh $v1, 4($a0); lw $v0, 0($a2);
sh $zero, 6($v0)`, with a frame 8 bytes larger than the locals explain. Two sibling functions in the same file have
the same loop without the `move` and with `lh $v0`. Seven earlier sessions (about 40 spellings of the copy, a toy grid
of field types, every profile) stopped at 170 and then 140 with `s64 v = (u32)a->start; a->cur = v;`, which keeps the
`move` but adds `move $v0, $zero` for the high word.

The source change, and the measured result before and after (scores, the judge used):

All scores from the app's judge (`fast_judge.py`, confirmed with `compile_and_diff`; the app records 0).

| step | source | score |
|---|---|---|
| saved best | `s64 v = (u32)a->start; a->cur = v;`, `s32 pad[2];` | 140 |
| 1 | `s16 x; x = a->start; if (x) { a->cur = x; } else { a->cur = x; }`, pad dropped | 40 |
| 2 alone | `if (x < 5) { a->cur = x; } else if (x > 0) { a->cur = x; } else { a->cur = x; }` | 55 |
| 3 alone | the cursor step as `do { pp++; } while (0);` | 65 |
| 2 + 3 | both | 0 |

Why, read from the compiler's own source (`sn64-gcc-2.7.2-source`: global.c, jump.c) and the `-da` dumps:

- An `s16` local set before a branch and read in the arms is a global pseudo set from `(subreg:HI ext)`. combine works
  inside one basic block, so it cannot fold the copy into the stores: the `move` stays. jump2 (after reload) cross-jumps
  the identical arms into one store; the conditional branch then jumps to the next instruction and is deleted. The
  extension's leftover `(use (reg))` after combine is an uninitialised pseudo live from entry; it gets a stack slot,
  which is the target's 8 extra frame bytes (no `pad` local needed).
- With one test the extension (`lh`) dies in its own block and local-alloc gives it `$v0`. Tested again in a second
  block (`x > 0`) it is global, and global.c's pass 0 skips registers other conflicting pseudos prefer, so it takes
  `$a1`, which moves the counter and cursor on.
- A first test that needs a compare temporary (`x < 5`: `slti` into a local in `$v0`) keeps `$v0` busy while the
  halfword local is live, so the local takes `$v1`. jump.c's `delete_jump` deletes the `slti` with the branch.
- `do { pp++; } while (0)` adds a loop level of reference weight to the cursor, so its priority passes the counter's
  and the cursor takes `$a2`, the counter `$a3`.

Library: decomp-repair `identical_arm_guard_chain` (Rust, RetroReversing/decomp-repair#3120) rewrites a narrow field copy (plain, or through a widened
temporary) into the chain, offers the chain together with a fence on each later cursor step as one child, and the
chain and the two-way `if (x)` alone. From the saved best (140) its first child scores 0.

Failed experiments that would otherwise be repeated:

- Passing the loop's registers to the final call (`func(a, x, pp, i)`, the sibling functions' scaffold) gives the
  right cursor and counter but needs `x = 0` before the loop (an extra `move`); uninitialised, `x` is live from entry
  across the setup calls and lands in `$s0`.
- A union or `s64` whose low word alone is set: live from entry (a partial set never kills), so it takes `$s0`/`$s1`.
- An addressable `s64` gives the frame but stores to the stack; `volatile` on the field keeps a copy only when the
  load's pseudo is global.
- Dead initialisations, ternaries (`x ? x : 0` folds), conditions without a temporary (`x < 0`, `x > 0`: 55),
  index-form loops (biv elimination, 1095), separate counters for the two loops (65), other SN builds (779+).

What is controlled evidence and what is one function:

One function. The four mechanisms (combine's one-block limit, jump2 cross-jumping and `delete_jump`, global.c's
pass-0 avoidance, loop-depth reference weight) are the compiler's documented behaviour; the constants `5` and `0` in
the guards only need the first test to use a temporary and the second to test the extension in another block.
