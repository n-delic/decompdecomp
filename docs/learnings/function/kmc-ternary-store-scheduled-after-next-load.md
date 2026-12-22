---
title: A store picked in an if/else on a single-use loaded temp is one ?: store, scheduled after the next load (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
families: tested_temp_arm_store_ternary
---

What the function (or case) looked like and the exact compiler and flags:

A 35-instruction N64 game-state setter in a racing game (`gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2`, the project's
default). A byte table read at a global index chooses one of two values (a global byte, sign-extended, or 1) for a
halfword global; then a guard may overwrite it with 6. The target computes the value in `$v0` in both arms
(`beql ...; addiu $v0, $zero, 1` / `lbu; sll; sra`), and at the join loads the next statement's global first and stores
afterwards: `lui $v1; lw $v1, D_80141940; lui $at; sh $v0, D_8014AC78`. The m2c draft (saved best, 270) stored in each
arm through a block-local `s8` and tested a `u8 temp` holding the table read; its only differing rows were the `sh`
placed before the `lw`.

The source change, and the measured result before and after (scores, the judge used):

`D_8014AC78 = (D_8014B7A0[gColorIndex] != 0) ? (s8) D_80150B20 : 1;` in place of the temp and the `if`/`else`
(the app's judge, `fast_judge.py`, and the app's `compile_and_diff`: 270 -> 0). Keeping m2c's casts
(`(u16) (s8) ((s8) D_80150B20) : (u16) (s8) (1)`) is also 0.

Failed experiments that would otherwise be repeated:

- Temp inlined into the test, stores still in the arms: 270.
- Ternary store, the `u8 temp` kept as the test: 270.
- `s8 v;` picked in an `if`/`else`, then `D_8014AC78 = v;`: 870.
- `v = c ? a : 1; D_8014AC78 = v;` through an `s8` local: 870.
- `t = D_80141940;` read before the store, the `if`/`else` kept: 870.
- `prove_chain.py --families all` on the saved best (app's pinned library): no child improves (174 judged). Today's
  decomp-repair main (`decomprepair propose`, 372 families): no child writes the store as a `?:`.

The two edits pay off only together. Hypothesis (from the diff, not read in the compiler source): the `?:` store
expands to one store at the join whose value pseudo is set in both arms, which the first scheduler sinks below the next
statement's independent global load; the arm stores (merged by cross-jumping) and a local stored once keep the store
first. decomp-repair rule `tested_temp_arm_store_ternary` (RetroReversing/decomp-repair#4130) offers both edits as one child.

What is controlled evidence and what is one function:

One function. The rule's child from the saved best, and from the plain `if (c) { G = A; } else { G = B; }` form, both
judge 0 on it; the other spellings above are measured on the same function only.
