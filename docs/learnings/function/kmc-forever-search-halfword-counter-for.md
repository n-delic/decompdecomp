---
title: m2c's for (;;) search over a shifted halfword counter is the s16 counter's for loop with a break (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 53-instruction N64 racing-game check (gcc-2.7.2-kmc `-G0 -mips3 -mgp32 -mfp32 -O2`): walk a byte-counted list of
scene slots, follow each slot's halfword row index into two 0x8B4-byte record tables, and return 0 as soon as a row's
kind is 2 and its speed is above 5.0f, else 1. The target loads the `s8` count with `lbu; sll 24; blez`, keeps the
shifted count in `$a3`, and at the loop's foot re-extends the stepped counter and the bound
(`addu $a1, $v0, $zero; sll $v0, $v0, 16; sra $v0, $v0, 16; sra $v1, $a3, 24; slt; bnez; sll $a0, $a1, 16`). The
found case leaves through `j` with `move $a2, $zero` in its slot.

m2c (and the saved best, 785) wrote it as `var_a1 = 0; if ((count << 0x18) > 0) { var_a0 = 0 << 0x10; for (;;) {
temp = (var_a0 >> 0x10) * 0x8B4; ...; if (A) { if (B) { r = 0; } else { t = var_a1 + 1; var_a1 = t; var_a0 = var_a1
<< 0x10; if (t < (s8) count) continue; } } else { <the same tail> } break; } }`.

The source change, and the measured result before and after (scores, the judge used):

The counter's `int` declaration as `s16`, and the guard plus `for (;;)` as one counted `for` with a `break` where the
result is cleared: `for (i = 0; i < (s8) count; i++) { temp = i * 0x8B4; ...; if (A) { if (B) { r = 0; break; } } }`.
785 -> 0 in one edit (app judge-worker, then the app's `compile_and_diff`), the raw byte-offset reads left as m2c wrote
them. The written-out form with typed record arrays (`extern s8 count;`, `gSceneSlots[i].m0`, `D_8012C020[row].m0`)
is exact too.

The `for` matters, not just the `break`: the same body as a guarded `do { } while (i < count)` is 980 with typed
records, because GCC 2.7.2 copies a `for`'s entry test and lays the test at the loop's foot after the body, which is
the target's order; the guarded `do` puts the step before the found case's exit.

Failed experiments that would otherwise be repeated:

- Folding only the duplicated tails into a `do`/`while` with `break` (shift counter kept): 1490; `loop_index_inline`
  then takes it to 620 and no family moves it further.
- The `for` with the byte-offset `gSceneSlots` read spelled `((s16 *) &gSceneSlots)[i * 0x45A]` and the bound as
  m2c's `(s8) count`: 455 (loop.c hoists `&gSceneSlots`); `loop_scaled_index_local` finishes it.
- The current library (decomprepair 0.6.1133) gave 159 children from the saved best and none improved on 785:
  `short_counter_loop` refuses a `do` body with braces and an `int` step temporary, `pointer_search_loop_index_for`
  takes only a one-level `if` with a plain counter, and `shifted_halfword_counter_loop` only m2c's one-variable
  high-half counter. decomp-repair #4220 gives that rule a second site for this shape (one child, 785 -> 0).

What is controlled evidence and what is one function:

One function. The rule's child was judged exact on it; the claim that the `for`'s copied entry test is what orders
the foot is read from the two layouts (980 for the guarded `do`, 0 for the `for`), not from the compiler's source.
