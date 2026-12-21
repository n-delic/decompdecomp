---
title: A literal two ifs compare against, kept in a saved register, is a local set before the preceding call (SN GCC 2.7.2)
kind: function
compiler: sn-n64-272-0006 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

A 309-instruction N64 save-list menu (SN GCC 2.7.2 build 0006, `-G0 -mips3 -O2 -mgas -meb -mhard-float`): a five-row
loop that fills each row's text with `sprintf`, five more `sprintf` lines, a cosine-driven fade, two arrow sprites drawn
with `queueSpriteDraw` and a cursor update. It was saved under build 0004 at 10547; earlier tuning of that best never got
under 9786. A plain rewrite from the target under 0006 scored 1525 on the first compile, so the saved best was a wrong
program tuned to the wrong build (the brief's warning held again).

The two tests `gMenuRowBase + 5 < 16` read `slt $v0,$v0,$s1` in the target, with `addiu $s1,$zero,0x10` in the delay
slot of the `bc1t` right after `cosf` returns: the constant sits in a saved register that the row loop had used for its
offset. Written as a literal, cse folds both compares into `slti $v0,$v0,0x10`.

The source change, and the measured result before and after (scores, the judge used):

`fast_judge.py --toolchain sn-n64-272-0006 --replace-flags='-G0 -mips3 -O2 -mgas -meb -mhard-float'`, then the app
(`compiler_experiments` trial EXACT, applied with `suggest`):

| step | score |
| --- | --- |
| plain rewrite from the target (records `MenuItem[]`, `SaveRec[]`, a 9-pointer string row type, float literals, neighbour func_800D0A34's fade clamp) | 1525 |
| `s32 max;` with `max = 16;` placed before `D_800E4BC0 += D_800E4BC4;`, and `< max` at both compares; the two `.next` stores written `[3]` first then `[7]` (the scheduler swaps them) | 725 |
| the format chosen by `if (pages == 1) fmt = ...; else fmt = ...;` with `sprintf` written once in each arm (`call_into_each_arm`; the literal written in the call instead of `fmt` gives the same 0) | 0 |

From the final source: without the `max` local 910; without the store swap 190; without the arm split 725.

Failed experiments that would otherwise be repeated:

- `max = 16;` right after the fade clamp's `if` (past the call): 1715. As an initialiser at function entry
  (`s32 max = 16;`): an extra saved register (`$s7`, frame 0x58).
- `fmt = (pages == 1) ? A : B;` before one `sprintf`: 725, the same as the `if`/`else`; only the call in each arm moves it.
- `selected_value_tail_into_arms` (the rule) keeps `fmt` and also moves the following flags store into each arm: 834.
- Rereading `rec->w0 >> 8` instead of a `pages` local, or a 24-bit bitfield for it: 940 either way (the local is right).

What is controlled evidence and what is one function:

One function. The library's chain from the plain rewrite (`prove_chain.py --families all`) takes `call_into_each_arm`
(950) and `independent_statement_swap` (910) and stops: `constant_in_local` offers a held constant only for a loop bound,
so the `if`-compare local is repair request 1797890004-47e3. The matched neighbour func_800D0A34 compares the same row
base against a global count instead, which is why its compares never needed the local.
