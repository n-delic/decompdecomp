---
title: m2c's goto failure tail as a leading guard return, late word fields as entry locals and a three-way choice stored in each leaf (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: controlled
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 189-instruction actor update in an N64 racing game (gcc-2.7.2-kmc `-G0 -mips3 -mgp32 -mfp32 -O2`). It reads a
flags word at `+0x2C` once, tests the play mode and two globals, and then:
- formats a countdown into a digit string;
- sets a display size by the word's low nibble;
- picks the digit character for this actor and refreshes its frame rectangle when the word's middle nibble differs or
  its high nibble is zero.

Its failure path `return setActorFlagAndRefresh(arg0, 1) & 0xFF;` is reached from the entry test and from
`c == 0x20` later. The target has the following shape:
- It extracts all three nibbles at entry (`srl $v0, $v1, 8; andi $s3; sltiu $s3, $s3, 1; andi $s1, $v1, 0xF;
  srl $v1, $v1, 4; andi $s4`).
- It keeps one copy of the failure call in place after `bne $s1, $v0` (the `0x20` test), and the entry tests
  branch into it.
- It ends with a single `sh $v0, 0xE($s0)` after the `0x14`/`0x23`/`0x32` choice, the constants in `$v0`.

The saved best was m2c's draft (2720). The draft had these problems:
- Its body was one `if (cond) { ...; if (c == 0x20) goto block_28; ...; return 1; }` with `block_28: return ...;`
  at the end.
- It computed the nibbles where they are read.
- It reused `bitTest0` for both the low nibble and a later `D & 8`.
- It chose the display size as `if (lo == 0) v = 0x14; else { v = 0x32; if (lo == 1) v = 0x23; } p->e = v;`.

The source change, and the measured result before and after (scores, the judge used):

Four edits, each measured by reverting it alone from the exact source (`fast_judge.py`, the app's judge worker). The
match was confirmed with `compile_and_diff`:

- The failure tail as a leading guard clause, `if (!(cond)) { return E; }`, with the inner `goto block_28` written
  as the same `return E;`. Reverted (m2c's goto tail): 720.
- The middle and high nibbles as locals set at entry beside the low one: `mid = (t >> 4) & 0xF;` and
  `hiZero = ((t >> 8) & 0xF) == 0;`, tested later as `(mid != c) | (hiZero != 0)`. Both reverted: 1376. Only
  `mid` at entry: 745. Only `hiZero`: 435. The order of the three entry statements does not matter (three orders
  all 0).
- The `D & 8` bit in a local of its own (`bit = D & 8; var_a1 = bit != 0;`). Reverted to `(D & 8) != 0` inline: 350.
  Reverted to the reused low-nibble local: 345.
- The size stored in each leaf (`if (lo == 0) { p->e = 0x14; } else if (lo == 1) { p->e = 0x23; } else { p->e =
  0x32; }`). Reverted: 20, with four rows where the value is in `$v1` instead of `$v0`.

Why. The compiler-pass explanations below are read from the gcc-2.7.2 source and match the dumps, but they are
hypotheses.
- **Guard.** `jump.c` cross-jumps two jumps to one label whose preceding insns match, and it keeps the later copy:
  the earlier jump is redirected. With m2c's copy at the function's end, that copy falls into the epilogue and the
  body's copy becomes a branch to it. With the guard first, the guard's copy is the earlier one, so the body's copy
  stays in place, as in the target.
- **Leaf stores.** `explain_regs.py` shows the shared size local as a global pseudo (`global.c`). It is live
  across the `li $v0, 1` of the `lo == 1` test, so it can't have `$v0`. With a store per leaf, each constant is
  block-local in `$v0`, and jump2 cross-jumps the three `sh` instructions back into one.

Failed experiments that would otherwise be repeated:

- Spellings of the play-mode test that compile to identical instructions (`grid.py` hint):
  - `pm == 9 || pm == 3`;
  - `!((pm != 9) & (pm != 3))`;
  - `(pm != 9) && (pm != 3)` in the inverted guard;
  - `!(... && ...)` around the whole test.
- For the size choice, these compile like the shared local:
  - `s16`, `s32` or `u16` for the local;
  - the choice written `if / else if / else` into the local.
- A `switch (lo)` for the size choice: 795. The nested ternary: 480.
- `hiZero = !((t >> 8) & 0xF)` tested as `| hiZero`: 870. `hiZero` kept as the masked field and tested as
  `| !hiZero`: 525.

What is controlled evidence and what is one function:

The single reverts above are controlled for this function. From each revert, `prove_chain.py --families all
--max-judged 0` with the shipped library:
- reaches 0 by itself for the `bit` local (`branch_local_reuse`);
- reaches 0 for the goto tail once the guard is already an `if (!cond) goto L;` (`goto_shared_tail`);
- finds nothing for the other steps.

From m2c's draft it stops at the 400-variant cap with no improving child, and uncapped it stalls at 1490 or 1415.
Four decomp-repair rules close the gaps (#4354):
- `goto_tail_body_guard_return` (1520 -> 0 on the draft with the other steps taken);
- `late_word_field_entry_local`;
- `late_word_zero_field_entry_local`;
- `else_default_override_store_leaves` (20 -> 0).

With them, `prove_chain` reaches 0 from the draft by itself:
1. `goto_tail_body_guard_return`: 1205.
2. `late_word_field_entry_local`: 1080.
3. `late_word_zero_field_entry_local`: 560.
4. `arm_private_rename`: 20.
5. `else_default_override_store_leaves`: 0.
