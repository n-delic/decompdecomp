---
title: ido pre-increment clamp and uopt v0/v1 swap
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: observation
date: 2026-12-18
---

What the function (or case) looked like and the exact compiler and flags:

A 65-instruction N64 function (`func_8029DDD8` in Aero Fighters Assault) built with `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`.
The saved best (score 152) expanded a clamped `u8` counter update at `D_80348B50 + 0x66` using an inner `int temp;` and `temp_a0`:
```c
int temp;
temp = *(u8 *)((s8 *)&D_80348B50 + 0x66);
temp += 1;
temp_a0 = temp;
*(u8 *)((s8 *)&D_80348B50 + 0x66) = temp_a0;
if (((*(u8 *)((s8 *)&D_80348B50 + 0x66)) & 0xFF) >= 4) {
    temp_a0 = (temp_a0 - 1) & 0xFF;
    *(u8 *)((s8 *)&D_80348B50 + 0x66) = temp_a0;
}
if ((temp_a0 & 0xFF) == 3) {
    *(u8 *)((s8 *)&D_80348B50 + 0x5C) = *(u8 *)((s8 *)&D_80348B50 + 0x5C) | 0x10;
}
```
This left `temp_a0`'s earlier spill at `0x28($sp)` instead of `0x2c($sp)`, emitted an extra `andi 0xff` after the decrement, and mismatched register assignments in the counter block.

The source change, and the measured result before and after (scores, the judge used):

Measured with the app's exact judge (`fast_judge.py` and `compile_and_diff`):
1. Folding the expanded increment and removing `int temp;` into `if (++L >= 4) { L--; }` (with `if (L == 3) ...`): **152 -> 55**. The spill slot (`0x2c($sp)`), every instruction, and the `bnez` delay slot (`sb $t2, 0x66($v1)`) all matched; only an IDO UOPT `$v0`/`$v1` swap between `&D_80348B50` and the CSE'd `u8` value remained.
2. Converting the following `if (L == 3) { ... }` into a single-case `switch (L) { case 3: ... break; }` (or inverting the clamp to an empty-then `if (++L < 4) {} else { L--; }`): **55 -> 0** (byte-identical). Hypothesis from measured IDO 7.1 `-O2` output (IDO has no public source): the extra control-flow block changes UOPT's register-colouring order between the address CSE and the byte-value CSE.

Failed experiments that would otherwise be repeated:

- Post-increment before `if` (`L++; if (L >= 4) L--;`): **310** (moves `sb` out of the `bnez` delay slot).
- `if (++L > 3)`, `--L`, `extern u8 D_80348B50[]`, `extern s32 D_80348B50`, or `s32` callee prototypes: all **55** (same `$v0`/`$v1` swap).
- `if ((L += 1) >= 4)`: **180**.
- Local `u8 v = ++L;` or pointer local `Unk *p = &D_80348B50;`: **702** / **2107**.

What is controlled evidence and what is one function:

One function. Automated in `decomp-repair` as the Rust-only family `preinc_clamp_condition`, which proposes both the fold+switch and fold+empty-then-else children directly from `best.c` (`152 -> 55 / 0 / 0`).
