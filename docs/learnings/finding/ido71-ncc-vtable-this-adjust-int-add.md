---
title: IDO 7.1 NCC normalises pointer+offset in vtable this-adjustment; integer sum preserves offset-first addu
kind: finding
compiler: ido-7.1-ncc -O2 -mips2 -G 0 -non_shared -Wab,-r4300_mul
evidence: verified
date: 2026-12-11
families: [vtable_this_adjust_int_add, vtable_this_adjust_int_add_all]
---

What the function (or case) looked like and the exact compiler and flags:

A 114-instruction N64 matrix-update function (`func_80288040` in Aero Fighters Assault) containing a cfront-style C++ virtual method call through a vtable (`M2C_FIELD(temp_v0, M2C_UNK (**)(void *, f32 *), 0x64)(M2C_FIELD(temp_v0, s16 *, 0x60) + (s8 *)arg0, sp58)`) followed by three linear interpolations (`base + D * (target - base)`). Built with `ido-7.1-ncc -O2 -mips2 -G 0 -non_shared -Wab,-r4300_mul`.

Under the project's default `ido-7.1` (C `cfe`, `-O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`), the saved best scored 10 with only two float `add.s` operand-order diffs (`sp58[13]` and `sp58[14]` emitted `add.s $f8, $f6, $f14` instead of `add.s $f8, $f14, $f6`, and `add.s $f6, $f4, $f16` instead of `add.s $f6, $f16, $f4`). `cfe` canonicalised both adds regardless of C operand order or temporaries.

The source change, and the measured result before and after (scores, the judge used):

1. Wrapping the C candidate in `#ifdef __cplusplus\nextern "C" {\n#endif` ... `#ifdef __cplusplus\n}\n#endif` and compiling with `ido-7.1-ncc -O2 -mips2 -G 0 -non_shared -Wab,-r4300_mul` (`edgcpfe`) with all three interpolations in `base + (D * (target - base))` order immediately eliminated all three `add.s` diffs (score 20, standalone app judge `fast_judge.py`): only two `mul.s` operand orders (`(15.0f * sp50[1]) * D_8033EA30[0]`, `(-10.0f * sp50[1]) * D_8033EA34[0]`) and one `addu` operand order in the virtual call `this`-adjustment (`addu $a0, $s0, $t6` vs target `addu $a0, $t6, $s0`) remained.
2. Putting `D_8033EA30[0]` and `D_8033EA34[0]` first in the two `mul.s` expressions and rewriting the virtual call's `this`-adjustment from `M2C_FIELD(temp_v0, s16 *, 0x60) + (s8 *)arg0` to `(void *)((s32)M2C_FIELD(temp_v0, s16 *, 0x60) + (s32)arg0)` reached score 0 (byte-identical) in both `fast_judge.py` and the app's `suggest` judge.
3. Hypothesis (not confirmed in `edgcpfe` source): `edgcpfe` normalises pointer+integer addition (`off + (s8 *)ptr`) with the pointer operand first (`addu $a0, $s0, $t6`), whereas integer addition `(s32)off + (s32)ptr` preserves the written `offset + this` order (`addu $a0, $t6, $s0`).

Failed experiments that would otherwise be repeated:

- Under `ido-7.1` (`cfe`), swapping `add.s` operands, parenthesising, staging the difference or product in float locals, or reordering the `sp58[12]`/`[13]`/`[14]` statements all remained at score 10 or worse (earlier agents tried all of these across 8 sessions).

What is controlled evidence and what is one function:

- One function (`func_80288040`, 114 instructions), verified byte-identical (10 -> 20 -> 0) in both the standalone judge and the live app (`suggest`). Automated as the Rust-only `vtable_this_adjust_int_add` family in `decomp-repair` PR #2894.
