---
title: Chained default/override pairs want one shared local per pair, written back into the first variable
kind: function
compiler: sn-n64-281 -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: observation
date: 2026-12-14
families: override_pair_shared_base
---

What the function (or case) looked like and the exact compiler and flags:

A 34-instruction table lookup in an N64 bowling game (SN 2.8.1, `-G0 -mips3 -O2 -mgas -meb -mcpu=VR4300
-mhard-float -mfp64`): a byte field `v >= 7` is reduced by 7, by 15 more when a word flag is set, taken `% 3`
and offset by 7 or 10, then indexes a table of `f64` pairs. The target computes `addiu $v0,$t0,-7` before the
flag's `lw`, then `beqz $t1; move $t0,$v0` / `addiu $t0,$v0,-0xf`, and adds 7 or 0xA to one remainder.
m2c's draft (`y = (x - 7); if (c) { y = (x - 7) - 0xF; }  x = ((y & 0xFF) % 3U) + 7; if (c) { x = ((y &
0xFF) % 3U) + 0xA; }`) scored 370: the compiler folds `(x - 7) - 0xF` into one `addiu -0x16`.

The source change, and the measured result before and after (scores, the judge used):

From the saved best (370, fast_judge, confirmed by the app's compile_and_diff on the hand version):
1. Each pair reads one shared local and writes back into the chain's first variable:
   `y = x - 7; x = y; if (c) x = y - 15;  y = (x & 0xFF) % 3U; x = y + 7; if (c) x = y + 10;`
2. Both locals `u8` (the `& 0xFF` masks are byte arithmetic).
3. `y = x - 7` moved above the flag's load, at the head of its block.
4. The staged copy `s32 temp; temp = LOAD; c = temp;` collapsed into `c = LOAD;`.
Alone: 1 = 950 (with the `% 3` local 250), 2 = 370, 1+2 = 320, 1+2+4 = 60, 1+2+3 = 125; all four = 0.
The decomp-repair family `override_pair_shared_base` emits the four together as one child (and the partial
ones); its child from the exact saved best scores 0.

Failed experiments that would otherwise be repeated:

- A separate local only for `x - 7` (`b = x - 7; y = b; if (c) y = b - 15;`) still folds: 455.
- `if (c) v = v % 3 + 10; else v = v % 3 + 7;` and a `?:` on the offset: 230 or worse (arms swap).
- All 385 children of `prove_chain --families all` stayed at or above 370.

What is controlled evidence and what is one function:

One function. Which of edits 3 and 4 matters for scheduling is a hypothesis (the staged copy and the late
subtraction gave other registers); it was not read from the compiler's dumps.
