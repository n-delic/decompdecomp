---
title: IDO 7.1 extern global comparison bound to local variable allocates $v0
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: observation
date: 2026-12-14
---

What the function (or case) looked like and the exact compiler and flags:

- `aero-fighters-assaul` `func_802B1884` (93 instructions), compiled with
  `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`.
- After restoring the clean parameter signature (`u8 *arg0, u8 *arg1, u8 *arg2`), every instruction
  matched except: (1) stack frame was `0x50` instead of `0x58` (score 139; adding 8 bytes of unused
  locals gave score 95 with 19 register diffs and 0 stack/order diffs), and (2) both loads of
  `extern u8 D_8032AA80` in `if (... && (D_8032AA80 == 7 || ...))` and `if (... && D_8032AA80 == 3)`
  allocated `$t1` and `$t6` instead of `$v0`, shifting every subsequent `$tN` temporary by 1 or 2.

The source change, and the measured result before and after (scores, the judge used):

- Declared a local `u8 d;` (matching `extern u8 D_8032AA80;`) at the end of the declaration block
  and wrote `((d = D_8032AA80) == 7 || ...)` and `(d = D_8032AA80) == 3`.
- Hypothesis (unconfirmed in proprietary IDO source): comparing an `extern` scalar global directly
  allocates an expression temporary from the sequential `$tN` pool, whereas assigning the global to
  a declared local in the condition causes IDO 7.1 `-O2` to allocate the load to `$v0` at each site
  and reserve the local's stack frame slot.
- Measured with `fast_judge.py` and verified via app `compile_and_diff`:
  - Saved best -> matched: `94 -> 0` (byte-identical, rev `44b27c63a086cbe97f63`).
  - Clean unpadded C (`cand1.c`) -> `ido_global_compare_local_assign` child: `139 -> 0` (both `u8`
    and `s32` local variants judged `0`).
  - Clean padded C (`cand2.c`, 19 regalloc diffs) -> with `u8 d;` binding: `95 -> 20` (0 regalloc
    diffs; removing the 2 unused pad locals gave `0`).
- Implemented as Rust-only `decomp-repair` family `ido_global_compare_local_assign`
  (RetroReversing/decomp-repair#3348).

Failed experiments that would otherwise be repeated:

- `extern volatile u8 D_8032AA80;` -> score `585` (worse).
- Nesting the `if (sp54 == 0) { if (D_8032AA80 == ...) ... }` guards -> score `95` (no change).
- Local-search `local_weight_ladder`, `temporary_hoist`, `run_weight_scope` on the saved best
  (`94`) produced 0 improvements across 1017 proposals.

What is controlled evidence and what is one function:

- Single-function observation on `func_802B1884` under `ido-7.1 -O2 -mips2 -G 0`; verified
  end-to-end by running `decomprepair run ido_global_compare_local_assign` on clean C (`139 -> 0`).
