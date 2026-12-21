---
title: IDO 7.1 indirect vtable double-deref strip, stack-home order, and block-local global compare
kind: function
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-21
---

## Function and compiler

- **Function:** `func_802AF580` (polished as `checkObjectContact`, 123 instructions, N64, Aero Fighters Assault)
- **Compiler / flags:** `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`
- **Symptom:** Saved best (score 472) had three issues:
  1. `sp84` sat at `0x90($sp)` instead of `0x84($sp)` (2 stack diffs + 1 operand diff) because the scalar locals were declared in the wrong order relative to IDO 7.1's top-down stack-home allocation.
  2. The cfront vtable call was double-dereferenced: `(*(void (**)(void *, void *))(*(u8 **)((u8 *)temp_v1 + 0x14)))(...)`, emitting an extra `lw $t9, ($t4)` and breaking the `jalr` delay slot (2 extra + 1 different insn, ~400 points).
  3. Direct comparison `if ((var_s1 == 0) && (sGameMode == 7))` allocated `sGameMode` to `$t8` (the next `$t` temporary register) instead of `$v0`, rotating every subsequent temporary register (`$t8->$t9->$t0->$t1->$t2->$t3`, 13 regalloc rows, score 65).

## Source change and measured results

Measured with the app's `fast_judge.py` and confirmed byte-identical with `compile_and_diff` (`setup.py try`, rev `3058e4ae2bbfaf80153c`):

1. **Order scalar stack homes (`var_s1, temp_v0, sp8C, sp88, sp84, sp80, temp_v0_4, temp_v1, f32 sp38[16]`):**
   - Eliminated all stack-offset diffs (`sp8C..sp80` at `0x8C..0x80`, `sp38[16]` at `0x38..0x77`, frame `0x98`): **score 472 -> 465**.
2. **Strip the spurious inner `*(u8 **)` dereference on the indirect vtable call (`(*(void (**)(void *, void *))((u8 *)temp_v1 + 0x14))`):**
   - Removed the extra `lw $t9, ($t4)` and restored `addu $a0, $t2, $v0` in the `jalr $t9` delay slot: **score 465 -> 65** (472 -> 72 directly on the saved best).
   - Generalized as Rust-only `decomp-repair` family `indirect_call_double_deref_strip` (PR RetroReversing/decomp-repair#3791).
3. **Stage `sGameMode` in a block-local `u8` (`if (var_s1 == 0) { u8 mode = sGameMode; if (mode == 7) { ... } }`):**
   - Hypothesis (unconfirmed in IDO source, which is proprietary): assigning `sGameMode` to a fresh block-local `u8` causes IDO 7.1 `-O2` to allocate the load into `$v0` instead of consuming `$t8` from the temporary register ring, eliminating all 13 remaining regalloc rows: **score 65 -> 0** (exact byte-identical match, 123/123 instructions). Note: `ido_global_compare_local_assign` already covers the same `$v0` allocation pattern via inline assignment.

## Failed experiments

- Reusing `temp_v0` for `temp_v0 = sGameMode` allocated `$a1` (preferred by the prior `func_802A93AC` call argument) instead of `$v0` (score 15, 3 regalloc rows).
- Nested `if` without a local, `switch (sGameMode)`, `(s32)sGameMode`, `extern u8 sGameMode[]`, or struct-wrapped `sGameMode.mode` all kept `$t8` (score 65).
- `extern volatile u8 sGameMode` regressed to score 310; `s8 mode = sGameMode` sign-extended and regressed to score 200.

## Scope of evidence

One function (`func_802AF580` / `checkObjectContact`), verified end-to-end with the exact IDO 7.1 judge (`score 0`). `indirect_call_double_deref_strip` verified on both the saved best (`472 -> 72`) and ordered-stack candidate (`465 -> 65`).
