---
title: A menu's selection byte read as a record member, a literal-choice call argument as a call per arm, and a flag set after the clamp (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 439-instruction N64 sound-option menu (KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`, the function's own profile,
unchanged): three calls whose argument is `1` or `2` by a compare of the selected row, two float volume clamps that also
set a `changed` flag, and a selection byte stepped in three blocks, each time clearing and setting an `s16` entry of a
table indexed by it and passing the byte to a call. The saved best was m2c's draft plus search scaffolding, 8538, frame
0x58 against the target's 0x28.

The source change, and the measured result before and after (scores, the judge used):

Scores from the app's judge-worker (`fast_judge.py`), the last confirmed with `compile_and_diff` (byte-identical).

| step | score |
| :-- | --: |
| m2c's saved best | 8538 |
| typed rewrite from the target (table as `s16 *`, the asset record's member, `for` loop, `return 1/0`, the 5th call argument kept) | 5483 |
| the byte read through a pointer local in each block (`s8 *p = &G;`) | 3083 |
| that pointer to a one-member record, uses `p->v` | 1853 |
| `G2 = 1;` (a plain global) written before the block's table store | 1488 |
| `v = 2; if (c == k) { v = 1; } f(v);` (m2c) as `if (c == k) { f(1); } else { f(2); }`, three calls | 310 |
| the call's byte argument read into a `u8` local before `G2 = 1;` (`idx = p->v; G2 = 1; f(idx);`) | 70 |
| `changed = 1;` after the clamp `if`, not between the update and the clamp (both clamps) | 0 |

Why, from the compiler's source (gcc-2.7.2 reconstruction):
- cse.c `invalidate_memory`: a store whose address is a sum (`D[i] = 0x401;` through a pointer global) invalidates
  only remembered loads marked in-struct or with varying addresses. expr.c marks an `INDIRECT_REF` in-struct only for a
  summed address or an aggregate, so `*p` with `p` a known constant survives the store and the byte is reused
  (`andi $a0, $v0, 0xff`) where the target reloads it (`lbu $a0, 0($a0)`). A member read (`p->v`) is in-struct and is
  reloaded. The record also removed the dead sign-extension pseudos of the CSE'd byte, each of which had kept a frame
  word.
- cse.c `cse_end_of_basic_block` follows jumps and skips blocks at -O2 (`PATHLENGTH` 10), across calls: the compare
  constant of the second `== 1` test was carried into the later `== 1` test past two calls in `$s0`, and the third
  `== 2` compare shared the argument's register (`beql $v0, $a0`). With the call in each arm, jump's cross-jumping
  merges the two calls into the target's one `jal` and no constant is shared.

Failed experiments that would otherwise be repeated:
- `volatile s8 *p` (4718), the global as `s8 D[]` read as `D[0]` (4288), the store as `*(D + i + 1) = ..` (3083): none
  reloads the byte as the target does.
- The argument as a local in `if`/`else` form or a ternary (1853, same as the local), `(s16)` literals (1488),
  `u8`/`s16` local (1173), `(c != k) ? 2 : 1` (3278).
- Other flags: `-O2 -fno-cse-follow-jumps -fno-cse-skip-blocks` (2265), `-O1 -fschedule-insns -fschedule-insns2` (3090),
  with `-fstrength-reduce` (2265): the target is the default profile.
- `changed = 1;` first in the arm (70), a float temp for the update (70); `G2 = 1;` after the table store (675) or the
  argument without its `(u8)` cast (810).

What is controlled evidence and what is one function:

One function. The repairs were checked by running each rule on the C just before its step and judging the child: they
reproduce each step's score (decomp-repair #4724: `held_byte_pointer_member_reads` 3083 -> 1248,
`literal_choice_call_in_arms` 1488 -> 310, `narrow_call_argument_read_before_store` 675 -> 70,
`flag_literal_after_float_clamp` 70 -> 0; #4725: `then_arm_duplicate_literal_sink`, m2c's `v = 0; if (c) { f(); v = 0; }`,
8538 -> 8443 on the saved best). The alias and CSE explanations are read from the compiler's source and agree with every
variant above; they were not traced pass by pass for this function.
