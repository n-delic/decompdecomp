---
title: IDO 7.1 C++ constructor pointer-offset CSE spill requires inlining sp24, hoisting the field store, folding temp_v0, and unwrapping do-while(0) together
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-14
---

What the function (or case) looked like and the exact compiler and flags:

An N64 C++ constructor (`aero-fighters-assaul/func_8031CEA0`, 43 instructions, `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`)
that allocates an object if `arg0 == NULL`, calls a base constructor, calls an array-member initializer with `(u8 *)arg0 + 0xF0`, stores that same
subobject pointer into `*(void **)((u8 *)arg0 + 0xB4)`, initializes several scalar/float fields, and calls a finalizer.

The target has frame `0x28`, CSE-spills `(u8 *)arg0 + 0xF0` to `0x24($sp)` before the array initializer call, and reloads it into `$t6` immediately
after the call. The saved best (score 57) kept m2c's explicit `void *sp24;` and `void *temp_v0;` locals, stored `sp24` to `0xB4` after four other
stores, and wrapped the trailing call in a permuter-added `do { func_8031CF94(arg0); } while (0);` fence (which trapped the search in a local minimum
with a `0x30` frame and shifted `$t6..$t0` registers).

The source change, and the measured result before and after (scores, the judge used):

Controlled ablation measured with the standalone app judge (`fast_judge.py`) and confirmed byte-identical in the live app (`compile_and_diff`):
- Saved best (`best.c`, with `sp24`, `temp_v0`, late `0xB4` store, `do {} while (0)`): **57**
- Unwrap `do {} while (0)` alone (`plain.c`): **522** (regression)
- Fold `temp_v0` alone (`(arg0 = SystemHeap_Malloc(0x21C), (arg0 != NULL))`): **61** (regression)
- Fold `temp_v0` + inline `sp24` (keep `0xB4` late, keep `do {} while (0)`): **55**
- Fold `temp_v0` + inline `sp24` + hoist `0xB4` right after `SystemHeap_RunBlockFunc8` (keep `do {} while (0)`): **55**
- Inline `sp24` + hoist `0xB4` + unwrap `do {} while (0)` (keep `temp_v0`): **2** (frame `0x30` vs `0x28`)
- All 4 edits together (inline `sp24` + hoist `0xB4` immediately after the call + fold `temp_v0` + unwrap `do {} while (0)`): **0** (byte-identical)

Automated in `decomp-repair` as the Rust-only `ido_ctor_cse_offset_store_hoist` family (`RetroReversing/decomp-repair#3322`), which emits the
combined 4-way rewrite as its first child and reaches `57 -> 0` in one step on `func_8031CEA0`.

Failed experiments that would otherwise be repeated:

Every 1-, 2-, and 3-edit subset stalls or regresses (2, 55, 61, 520, 521, 522). In particular, removing `do {} while (0)` alone jumps 57 -> 522,
and prior agents who dropped `temp_v0` or `sp24` without hoisting the `0xB4` store right after `SystemHeap_RunBlockFunc8` could not get IDO 7.1
to CSE-spill `(u8 *)arg0 + 0xF0` to `0x24($sp)` with the `$t6` reload.

What is controlled evidence and what is one function:

Controlled 4-way ablation on one function (`func_8031CEA0`, verified byte-identical in both `fast_judge.py` and the live app); the same constructor
shape appears across multiple sibling constructors in the same project (`func_8031D650`, `func_8031D2C4`, `func_8031E028`).
