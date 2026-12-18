---
title: IDO 7.1 switch direct constant returns combined with truthy condition inlining
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: observation
date: 2026-12-18
---

What the function (or case) looked like and the exact compiler and flags:

- Project: `aero-fighters-assaul`, `func_802C57D8` (103 instructions), compiled with
  `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`.
- Saved best (score 310) used a `switch` over a call result where every arm assigned a
  constant (`ret = 1;` / `ret = 0;`) and `break;`ed to a trailing `return ret;`, and each
  inner check staged `t = *(s32 *)((s8 *)arg2 + 0x18C) + 1; if (t != 0)`.
- Target assembly kept the return value in `$v0` (`or $v0, $zero, $zero` before branches)
  and emitted `addiu $t9, $t8, 1; beqz $t9`, whereas the saved best placed `ret` in `$v1`
  and `t` in `$v0`.

The source change, and the measured result before and after (scores, the judge used):

- Replacing `ret = K; ... break; ... return ret;` with direct `return K;` statements AND
  inlining `t = expr + 1; if (t != 0)` as truthy `if (expr + 1)` (dropping `!= 0` and
  removing both `s32 t;` and `s32 ret;`) matched byte-identically:
  - Saved best: **310** (`fast_judge.py` and app judge)
  - Combined change (`decomp-repair` PR #3655, `switch_constant_return_truthy` child 0): **0**
    (byte-identical, 103 insns, rev `be7c5e27c2111f497055`).

Failed experiments that would otherwise be repeated:

- Direct `return K;` alone (keeping `t = expr + 1; if (t != 0)`): **2200** (regressed).
- Direct `return K;` + inlining `if (expr + 1 != 0)` (keeping `!= 0`): **2675** (IDO 7.1
  folds `x + 1 != 0` into `x != -1`, eliminating `addiu $t9, $t8, 1; beqz $t9`).
- Truthy inline `if (expr + 1)` alone (keeping `ret = K;` / `return ret;`): **170**.
- Changing `void *arg0, void *arg2` to `u8 *` or unwrapping `else` after `return` made no
  difference once the combined transform was applied (both scored **0**).

What is controlled evidence and what is one function:

- Controlled ablation on `func_802C57D8` (one function, four single-variable ablations via
  `fast_judge.py`). Confirmed matching idiom in two already-matched sibling functions
  (`func_802C5D68` and `func_802C5B84`). Automated as the Rust-only `decomp-repair` family
  `switch_constant_return_truthy` (RetroReversing/decomp-repair#3655).
