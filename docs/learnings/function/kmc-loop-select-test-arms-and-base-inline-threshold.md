---
title: A loop's constants the target recomputes in the loop are left there by loop.c's falling threshold; a value selected and then tested is the test in each arm (KMC GCC 2.7.2)
kind: function
compiler: KMC GCC 2.7.2 (gcc-2.7.2-kmc) -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 140-instruction N64 function in a racing game (KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2`, the project's profile,
unchanged) that sets up four wheel objects in a 4-pass loop. Each pass looks up an object from a record table
(`D + arg0 * 0xE8 + k * 4`) and copies three floats from a per-kind table. Then it either scales an identity basis
by one of two per-kind float tables or copies it, depending on whether the factor is `1.0f`. Last, it scales the
result again by a table entry `T[flag]` for the front or rear pair. The target:
- compares `!= 1.0f` in each arm (`lui $at, 0x3f80; mtc1; c.eq.s` twice, the factor in `$f2` in both);
- has one shared `mfc1 $a2; jal scale` and one shared `jal copy` (jump2 cross-jumping);
- recomputes `1.0f` and `T`'s `lui`/`addu` inside the loop;
- keeps the two factor addresses, the record base and the kind table in `$s3..$s6`, with a 0x30 frame.

The saved best (2149) had a `do { } while (k < 4)`, a `base` local set before the loop, and m2c's select
`if (k < 2) { var = B[idx]; } else { var = A[idx]; } if (var != 1.0f) { scale(&I, p, var); } else { copy(&I, p); }`.
Its frame was 0x38 (an extra `$s7`), and `T`'s address was hoisted into a saved register.

The source change, and the measured result before and after (scores, the judge used):

Three edits, judged with the app's judge (`fast_judge.py`, scoring version 2). All three together give 0:

| state | score |
|---|---|
| saved best | 2149 |
| `base` local inlined at its one use, loop term first: `(s16 *)(D + k * 4 + arg0 * 0xE8)` | 2029 |
| plus the select written as the test in each arm, `if (!(k < 2)) { if (A[idx] != 1.0f) { scale(&I, p, A[idx]); } else { copy(&I, p); } } else { ...B... }` | 110 |
| plus `for (k = 0; k < 4; k++)` for the `do`/`while` | **0** |

Each edit left out of the final source (one at a time), and the score that gives:
- term order `(D + arg0 * 0xE8 + k * 4)`: 1379
- `base` kept as a local: 2024
- the `var` select kept: 1919
- the arms in the other order (`if (k < 2)` with B's arm first): 240
- `do`/`while` kept: 110

Why, from the `-dL` loop dump. Each movable that move_movables takes lowers its threshold by 3 (`threshold -= 3`), and
a movable is desirable only while `threshold * savings * lifetime >= insn_count`. With the base sum written in the
loop, loop.c finds nine invariant parts of it (the `arg0 * 0xE8` chain, `D`) and moves them first. By the time it reaches the
`1.0f` (life 2, savings 2) and `T` (life 4, savings 2), both are "not desirable", so they stay in the loop as in the target.
With a `base` local, or with the sum ordered `D + arg0 * 0xE8 + k * 4`, fewer parts are made and `1.0f` or `T` is moved into
a saved register (`sdc1 $f20`, `$s7`, the 0x38/0x40 frame).

The branch order is reorg's. For a not-taken prediction (an `EQ` test), reorg only fills from the fall-through when
it owns that thread (`own_thread_p`), and `mostly_true_jump` predicts "taken" when the target label is followed by a
`NOTE_INSN_LOOP_VTOP`. The `for` loop's rotated exit test supplies that note: the second `beqz` gets `addiu $v0, $s2, 1`
from its target, as in the target. A goto loop gets `sll $v0, $a1, 2` from the fall-through instead (175 with
everything else right). That's also how to tell a structured loop from a goto loop here.

decomp-repair #4313 adds both steps as rules: `loop_base_sum_inline_counter_first` and `selected_value_test_into_arms`.
The third is `do_while_to_for` (module `block_register_repairs`). With these, the library's children reach 0 from the
saved best in three steps, each the best child of its step.

Failed experiments that would otherwise be repeated:

- A goto loop (`loop: ...; k++; if (k < 4) goto loop;`) with user pointers `pa = &A[idx]`, `pb = &B[idx]` set before it.
  loop.c doesn't run on a goto loop, so nothing is hoisted: 2149 -> 295, and 175 with `k = 0;` as the first statement.
  The last rows are the reorg fill above, which no spelling of the tail changes (the grid's 24 spellings of the entry
  address compiled identically).
- Structured loops (`for`, `while`, `do`/`while`, `do ... while (++k < 4)`) with `pa`/`pb`/`base` locals: 2084-2204.
  loop.c hoists `1.0f` and `T`.
- `D + arg0 * 0xE8` as `&D[arg0 * 0xE8 + k * 4]` or `D + (arg0 * 0xE8 + k * 4)`: 1569.
- The kind table read (`*(u8 **)(K + C[idx] * 4)`) written in the loop: 2854-4124. It's a load, and the loop's calls
  keep it in the loop, so it was a local set before the loop.

What is controlled evidence and what is one function:

One function. The ablation scores above are controlled: each changes one edit of the matched source and is judged
with the same judge. The loop.c and reorg explanations come from the `-dL` dump and from reading `loop.c`
(move_movables) and `reorg.c` (fill_eager_delay_slots, mostly_true_jump, own_thread_p) in the toolchain's source.
That source is a community reconstruction of KMC's, so the explanations are a hypothesis that fits the dumps.
