---
title: IDO 7.1 NCC virtual method switch dispatch and raw vtable this-adjustment pointer cast
kind: function
compiler: ido-7.1-ncc -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

`func_8028B7F0` in `aero-fighters-assaul` (N64, 120 instructions, C++ virtual method at vtable slot 2 of `D_80340780` / `D_80346470` / `D_8033EB40`), built with `ido-7.1-ncc -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712` (project default is C `ido-7.1` with the same flags).

1. **Small switch dispatch order:** Under `ido-7.1`, the 2-case `switch (*(s32 *)(arg0 + 0x18))` (`case 40:` then `case 22:`) sorts comparisons ascending (`0x16` then `0x28` with `bnel`), scoring **430**. Switching the profile to `ido-7.1-ncc` (`edgcpfe`) emits the target's source-order `beq` chain (`0x28` then `0x16` + trailing `b`), dropping the score from **430 -> 15**.
2. **Virtual `this`-adjustment `addu` operand order:** The remaining 15 points were 3 `addu` operand-order swaps (`addu $a0, $v1, $t6` vs target `addu $a0, $t6, $v1`) on raw-deref virtual calls `(*(f32 (**)(s8 *))(temp_v0 + 0x3C))(*(s16 *)(temp_v0 + 0x38) + temp_v1_own)`. Under `ido-7.1-ncc`, pointer addition puts the pointer operand first in `addu`. Performing the sum in `s32` and casting back to `s8 *` (`(s8 *)(*(s16 *)(temp_v0 + 0x38) + (s32)temp_v1_own)`) preserves the offset-first `addu` order and satisfies C++'s strict pointer conversion (C++ rejects implicit `void *` -> `s8 *`).

The source change, and the measured result before and after (scores, the judge used):

Measured with `fast_judge.py` and confirmed via `compiler_experiments` (trial `228da9834734f5719a98`):
- `ido-7.1` saved best: **430**
- `ido-7.1-ncc` saved best (no source edit): **15** (3 `addu` regalloc rows)
- `ido-7.1-ncc` + `(s8 *)(*(s16 *)(...) + (s32)temp_v1*)` on all 3 virtual calls: **0** (byte-identical)

Repair family: extended `vtable_this_adjust_int_add` / `vtable_this_adjust_int_add_all` in `RetroReversing/decomp-repair` PR #3779 to match raw `*(s16 *)(vt + OFF)` derefs and preserve the declared byte-pointer cast (`s8 *`/`u8 *`/`char *`, falling back to `void *`). Verified `decomprepair run vtable_this_adjust_int_add` on `best.c` emits `vtable_this_adjust_int_add_all`, scoring **0** with `fast_judge.py` under `ido-7.1-ncc`.

What is controlled evidence and what is one function:

One function (`func_8028B7F0`), corroborating `docs/learnings/finding/ido71-ncc-switch-source-order-beq-chain.md` and extending `vtable_this_adjust_int_add` from `M2C_FIELD` to raw pointer derefs.
