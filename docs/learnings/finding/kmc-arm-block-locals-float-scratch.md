---
title: a float-to-int scratch register takes $a0 from a variable shared by two arms (KMC GCC 2.7.2 -g)
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-23
---

A 133-instruction N64 function: a switch arm that moves two integers toward targets (`v += (s32)((target - v) * 0.15f)`),
in an `if (f > 0.0f) / else if (f < 0.0f) / else`. Every instruction was right but one pair of integer registers
(app's judge, score 30): the value in the second and third arms sat in `$a1`, the target's in `$a0`.

`fix_truncsfsi2` clobbers a scratch GPR (invisible in the listing) that local-alloc picks before global-alloc runs. A
local set in two inner blocks of one `else` is a global pseudo, so the scratch takes `$a0` first and the global
conflicts with it. With `s32 a; s32 b;` declared in each arm (and the closing statements copied into each arm) both are
block-local and the judge scored 0. The `.greg` dump shows it as `(clobber (reg:SI 4 a0))` on the `fix` insn.

Measured: the closing statements in both arms with the locals still shared scored 50 (worse than 30); with the locals
in each arm as well, 0. decomp-repair rule `arm_block_locals_and_tail_into_arms` does both.

Also needed in the same function: `t = f * K; t -= a;` in two statements (one statement: 90), and `case 2:` written
beside `default:` (without it GCC builds another compare tree: 730). One function each.
