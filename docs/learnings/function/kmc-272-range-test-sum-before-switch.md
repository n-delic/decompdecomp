---
title: A range test whose limit comes from a sparse switch: a real switch, the squared length before it, the vector as a frame array
kind: function
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

An N64 range test of 119 instructions (KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`). It takes an object and a racer
index, scales two record tables by `arg1 * 0x8B4` and `arg1 * 0x2C8` (`sll`/`addu`/`subu` products), and stores a
three-float difference to `0x0..0x8($sp)` that nothing reads back. Then it picks a limit from a halfword field
through GCC's balanced compare tree (`beq` on a pivot, `slti` pivot+1, `beqz`; 12 sparse values, 4 arms, no jump table)
and ends `c.lt.s; nop; nop; bc1t; addiu $v0, $zero, 1; addu $v0, $zero, $zero`. The `mul.s`/`add.s` of the squared
length come before the tree, with the last `add.s` in the first `beq`'s delay slot. `addiu $sp, -0x10` sits in the
middle of the body (the scheduler moves it).

The source change, and the measured result before and after (scores, the judge used):

The saved best was 6800: m2c's `--no-switches` compare tree, rewritten until it returned 0 always (not faithful). A
plain source written from the target was exact at the first compile (`fast_judge` 0, then the app's judge 0):
- `f32 v[3];` with `v[0] = (p->x - rec[3] * scale) - rec[0];` and the same for `v[1]` and `v[2]`;
- `dist = v[0] * v[0] + v[1] * v[1] + v[2] * v[2];` BEFORE the switch;
- `switch (*(s16 *)(p + 0x62)) { case ..: limit = 500.0f; break; ... default: limit = 75.0f; break; }`, the arms in
  the order of their blocks in the target (500, 300, 50, default);
- `return dist < limit;`.

From m2c's own switch draft (the irregular switch m2c gives without `--no-switches`), made compilable, 5020:
| edit | alone | together |
| :-- | --: | --: |
| `sp0`, `sp4`, `sp8` (dead scalar stores) as `f32 sp0[3]` | 3415 | |
| the compared sum set in a local before the `switch` | 2420 | 0 |
| `var_v0 = 1; if (!(..)) var_v0 = 0;` as `return a < b;` | 5020 (no change) | |

The library reaches 0 from the switch draft by itself: decomp-repair rule `compared_sum_local_before_switch`
(#4683, 2420), then `stack_value_run_array` (0) (`prove_chain --families all`).

Failed experiments that would otherwise be repeated:

- From the saved best's compare tree, `prove_chain --families all` stalls at 6025. No family or shipped rule turns
  this tree back into a `switch` (every switch/tree/ladder module and every rule run with `--only`). The app replaces
  any `/* irregular */` m2c switch with a `--no-switches` draft (`seeds._run_m2c`), even a structured one like this
  (repair request 1797977287-4158).
- `temporary_hoist` offers the sum as a local only right before the `if`, after the switch: no gain.

What is controlled evidence and what is one function:

One function, verified by the app's judge. The edit table is controlled for this function: each edit was applied
alone to m2c's switch draft and measured, then the pair. That GCC 2.7.2 keeps a computation where it is written relative to a
`switch` is the usual statement-order behaviour, not a pass traced in the compiler's source here.
