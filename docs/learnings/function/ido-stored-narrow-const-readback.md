---
title: IDO 7.1 unsigned narrow field store with immediate read-back instead of duplicate literal stores
kind: function
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-18
---

What the function (or case) looked like and the exact compiler and flags:

A 70-instruction N64 menu/state handler (`aero-fighters-assaul`, `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`). Two switch arms each wrote a constant byte into a struct field (`+0x86`) and then wrote the same constant to a global byte (`D_8032AA84`). In the target, the constant for arm 0 (`6`) was hoisted into the `beqz` delay slot in `$t9` and reused for both `sb` stores, arm 1 loaded `7` into `$t2` for both stores, and the trailing flag load used `$t3`.

The source change, and the measured result before and after (scores, the judge used):

The saved best (score 150, `fast_judge.py` and app judge) had signed `s8 *` field stores and duplicate literals:

```c
M2C_FIELD(arg0, s8 *, 0x86) = 6;
(*__base_D_8032AA84) = 6;
```

and similarly `7` in arm 1. Changing the field cast to `u8 *` and replacing the second literal store with a read-back from the just-stored field (matching matched neighbours in the same file) matched directly (app judge 150 -> 0):

```c
M2C_FIELD(arg0, u8 *, 0x86) = 6;
(*__base_D_8032AA84) = M2C_FIELD(arg0, u8 *, 0x86);
```

Measured ablation on the same function (`fast_judge.py`, `ido-7.1 -O2`):
- saved best (`s8 *`, duplicate literals `= 6` / `= 7`): 150
- dropping `__base_D_8032AA84` alias alone (`extern s8 D_8032AA84; D_8032AA84 = 6;`): 360
- read-back only, keeping `s8 *`: 260 (same 260 with or without `__base_D_8032AA84` or chained `dst = field = K`)
- `s8 *` -> `u8 *` only, keeping duplicate literals: 220
- **both together** (`u8 *` + read-back from the stored field in both arms): **0**

Implemented as Rust-only `decomp-repair` family `stored_narrow_const_readback`.

Failed experiments that would otherwise be repeated:

- Removing `__base_D_8032AA84` and writing scalar `D_8032AA84 = 6;` regressed 150 -> 360 because IDO allocated `6` into `$v0` (which is live at `beqz $v0`), preventing delay-slot hoisting.
- Chaining `(*D_8032AA84) = M2C_FIELD(arg0, s8 *, 0x86) = 6;` compiled identically to the `s8 *` read-back (260).

What is controlled evidence and what is one function:

Single-function controlled ablation under `ido-7.1 -O2` showing each half regresses alone (260, 220) while the combined rewrite reaches 0. The unsigned-field read-back idiom itself is corroborated by matched sibling functions in the same translation unit.
