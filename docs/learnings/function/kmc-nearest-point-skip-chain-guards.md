---
title: A nearest-point search: m2c's comma-cached skip chain is three guard clauses, the loop counts read as X[0] (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 149-instruction N64 leaf of a racing game, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`. It finds the track point
nearest a position (`s16` x, y, z): first over a main list (a `u16` count global, then a pointer to 6-byte points), then
over each of a byte count of 16-byte slot records (`s8` at 0 and 4, `u16` at 2, 6 and the point count at 0xA, a point
pointer at 0xC), skipping the caller's own slot and, by a mode byte, a slot whose start or end links back to it. The
target's signs: an empty 0x18 frame; the two count globals' addresses built `lui; addiu` before the loops and read
`lhu $v0, 0($t2)` / `lbu $v0, 0($t8)` in each loop test; `sltu $t7, $zero, mode` and `sltiu $t6, mode, 1` hoisted out of
the slot loop; `slt $v0, j, slot` recomputed before each `and` with them; `blez` loop-entry tests.

The source change, and the measured result before and after (scores, the judge used):

The app's judge (`fast_judge.py`, confirmed with `compile_and_diff`). The saved best was m2c's draft (3077): guarded
do-whiles over byte offsets stepped by 6 and 0x10, and the slot loop's skips as one condition with comma assignments
(`(v = j < slot, ((mode != 0) & (j < slot)) == 0) || (t = ..., v = j < slot, t->b0 != slot) || ...`) and a
`goto block_14` / `goto block_15` into the `else` arm. Rewritten from the target:

    for (j = 0; j < trackSlotCount[0]; j++) {
        if (j == slot) continue;
        if (mode != 0 && j < slot && trackSlots[j].slotA == slot && trackSlots[j].indexA == 0) continue;
        if (mode == 0 && j < slot && trackSlots[j].slotB == slot
            && trackSlots[j].indexB == trackSlots[slot].count - 1) continue;
        for (i = 0; i < trackSlots[j].count; i++) { /* the same distance test as the main list */ }
    }

| step | score |
|---|---|
| m2c's draft (saved best) | 3077 |
| the skip chain as nested `if (!(A && B && C && D))` guards, nothing else | 2233 |
| clean rewrite: typed records, indexed `for` loops, `continue` guards, scalar `extern u16 D_80142700;` | 1670 |
| the two counts declared `extern u16 D_80142700[]; extern u8 trackSlotCount[];`, read `[0]` | 0 |
| the same clean source with m2c's untyped `M2C_FIELD` reads and `s32` globals | 0 |
| that source with the main loop's `i * 6` written as an offset stepped `o += 6` | 490 |

From the 1670 source the library's `scalar_global_as_array` alone gives 0 (`prove_chain --families all --max-judged 0`).
From m2c's draft with only the offsets indexed (each from its own counter) and the skips as guard clauses (1012), the
library's own chain reaches 0: `counted_for_loop` 263, `constant_local` 60, `dead_scratch_reuse` 0.

Failed experiments that would otherwise be repeated:

- The `[0]` arrays on the m2c draft: no change (3077); the draft's structure decides first.
- `prove_chain --families all --max-judged 0` from the draft stalls at 2312, and its chain is unfaithful:
  `counted_loop_chain` gave the slot loop and the loop nested in it one counter, and `widened_field_read` read the
  `u16` at 0xA as an `s32` (repair requests 1797949329-8928 and -3a18). The skip chain as guard clauses is request
  1797949329-80c1; `clean_rewrite` makes no proposal on this draft.

What is controlled evidence and what is one function:

One function. The `X[0]` read of a scalar count keeping the symbol's address in a register matches
`scalar-global-in-struct-access.md` and the bounding-box entry under the same compiler.
