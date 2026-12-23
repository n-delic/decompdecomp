---
title: A float global hoisted into $fs0 is const, and a branch-likely select is an if/else in the target's arm order (KMC GCC 2.7.2 -O2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

A 174-instruction N64 menu-animation loop, gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 (the function's own profile).
It walks an array of 0x74-byte records (a state, a delay, a timer, a flag, two s16 object ids, two 3x3 float
matrices), and in two arms of a 3-case `switch` calls `rotate(angle, &rec.m)` where the angle is a float global G or
`-G`. The target loads G once before the loop into `$fs0` (`lwc1 $fs0, %lo(G)($at)`, `sdc1 $fs0` in the prologue, a
frame of 0x48) and computes every `-G` as `neg.s $fa0, $fs0`, but still loads G straight into `$fa0` where it is
passed as it is. One arm picks the angle with `beql $v0, $zero, L; neg.s $fa0, $fs0` and `lwc1 $fa0, G` in the
fall-through.

The source change, and the measured result before and after (scores, the judge used):

All scores from the app's standalone judge (fast_judge.py), then 0 confirmed by compile_and_diff.

| step | edit | score |
| :-- | :-- | --: |
| 0 | m2c draft (saved best) | 9238 |
| 1 | typed rewrite: `extern Rec D[];`, `D[i].member` everywhere, `for`, two real `switch`es, `continue` after the delay step | 4128 |
| 2 | `extern f32 G;` -> `extern const f32 G;` | 901 |
| 3 | second switch: `case 5: toggle flag; /* fall through */ case 3: state = 2; break;` (one shared `sw $v0, 0($s4)`) | 400 |
| 4 | `rotate(flag == 0 ? -G : G, m)` -> `if (flag != 0) { a = G; } else { a = -G; } rotate(a, m)` | 0 |

Step 2: GCC 2.7.2's loop.c moves a memory read out of a loop that makes calls only when the MEM is RTX_UNCHANGING_P,
which the declaration's `const` sets. Only the reads loaded into a pseudo (the `neg.s` operands) move; a read loaded
straight into `$f12` for a call is a hard-register set and stays, which is why the target has both. Plain `extern
f32`, every read stays in the loop and the frame is 8 bytes smaller (no `$fs0` save).

Step 4: a `?:` operand gives `bnez` and a `j` round the other arm; an if/else lays its arms out in source order, and
only the orientation whose `then` arm is the target's fall-through (the plain load) lets reorg fill the branch-likely
slot with the other arm's `neg.s`.

Failed experiments that would otherwise be repeated:

At 400, with the angle `?:` in each spelling: `flag != 0 ? G : -G` 400, `!flag ? -G : G` 400, `if (flag == 0) a = -G;
else a = G;` 400, `a = -G; if (flag != 0) a = G;` 1790, `a = G; if (flag == 0) a = -G;` 1405. Only the if/else with
the load in the `then` arm is 0. The other arm's `?:` (`flag ? -G : G`) already matched and needed no change.

What is controlled evidence and what is one function:

One function, each step judged alone in order. The library reproduces steps 2 and 4 with decomp-repair #4747's rules
(`const_float_global_loop_hoist`, `ternary_argument_select_local`, `ternary_argument_negated_select_local`) and step 3
with `switch_case_tail_goto` and `switch_join_host`: prove_chain from the step-1 source reaches 0 (4128 -> 901 -> 501
-> 411 -> 0). Step 1 (the record array from m2c's per-field symbols) is on the repair list (1797985384-5c85).
