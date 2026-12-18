---
title: IDO 5.3 beql operand order on local-vs-literal compare: hoist constant to initialized s32 local on left
kind: finding
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-18
---

What the function (or case) looked like and the exact compiler and flags:

A 103-instruction N64 entity-hit search loop (`func_80214CE0` in `aero-fighters-assaul`) whose saved best scored 215
under `ido-7.1` and **5** under `ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul`, with a single
remaining regalloc row: `beql $s6, $v1, 0x14c` in the target versus `beql $v1, $s6, 0x14c` in the candidate, where
`$s6` holds the loop-hoisted constant `0xFFFF` and `$v1` holds `t = *(u16 *)s0`.

The source change, and the measured result before and after (scores, the judge used):

Declare an initialized `s32` local at the top of the function for the sentinel literal (`s32 cmp_const0 = 0xFFFF;`)
and place it on the left of the equality comparison (`if (cmp_const0 != t && (s0[8] & 1))`).

Measured with the standalone judge (`fast_judge.py --toolchain ido-5.3`) and confirmed in the running app via
`compiler_experiments` + `suggest`:
- Saved best under `ido-5.3`: **5** (`beql $v1, $s6` vs target `beql $s6, $v1`).
- Hoisting `0xFFFF` into `s32 inv = 0xFFFF;` and comparing `inv != t`: **5 -> 0** (byte-identical, 103 instructions).
- `decomp-repair` family `compare_const_local_flip` (RetroReversing/decomp-repair#3630) reproduces **5 -> 0** directly
  on child 0 (`s32 cmp_const0 = 0xFFFF;` at function top, `cmp_const0 != t`).

Failed experiments that would otherwise be repeated:

- Swapping literal operand order (`0xFFFF != t`) or negating (`!(t == 0xFFFF)`) under `ido-5.3`: stayed at **5**
  (hypothesis: IDO 5.3 canonicalizes a local-vs-literal equality compare with the local first regardless of C operand
  order; IDO source is unavailable).
- Inlining `t` as `*(u16 *)s0 != 0xFFFF` or `0xFFFF != *(u16 *)s0` under `ido-5.3`: **20**.
- Changing `t` to `u16 t` under `ido-5.3`: **30**.
- Stripping `do { ... } while (0)` wrappers and writing a plain `for` loop with `*(u16 *)s0`: **930** (and **1980**
  with `u16 s1`).

What is controlled evidence and what is one function:

One 103-instruction function matched in the live app under `ido-5.3` (per-function profile applied via `suggest`);
`compare_const_local_flip` reproduces 5 -> 0 from the saved best under the standalone judge. The IDO 5.3
local-vs-literal canonicalization explanation is a hypothesis (IDO source is unavailable).
