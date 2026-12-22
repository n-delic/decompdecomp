---
title: A text-width scan's min/max update goes into each arm, and the centred width lives in the shared result (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 205-instruction N64 menu-layout function (KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`). One loop measures each
entry's text and keeps a running left and right edge, both dead after the loop (each only feeds itself, so flow keeps
them):

```c
if (arg6 != 0) {            /* two columns */
    term = measureTextWidth(...) + 4; temp_v1 = arg1 - term; if (temp_v1 < left) { left = temp_v1; }
    term_ = measureTextWidth(...) + 4; var_v1 = arg1 + term_;
} else {                    /* centred */
    temp_v0 = measureTextWidth(...); temp_a0 = arg1 - (temp_v0 >> 1); if (temp_a0 < left) { left = temp_a0; }
    var_v1 = temp_a0 + temp_v0;
}
if (right < var_v1) { right = var_v1; }
```

The saved best was 90: only saved registers rotated. The target has right in `$s1`, left in `$s2` and the centre
parameter in `$s4`; ours had the parameter in `$s2`, left in `$s1` and right in `$s4`. An earlier search had got there
with a goto loop and `do { } while (0)` fences that raised the references of some pseudos.

The source change, and the measured result before and after (scores, the judge used):

1. Write the `if (right < var_v1) { right = var_v1; }` at the end of each arm, and remove the fences: 195 -> 30
   (fences removed alone 195; the tail into the arms with the fences kept 150). With a reference in each arm, right has
   as many references as left and a slightly shorter life, so global.c (`floor_log2(refs) * refs / live`) ranks
   right > left > the offset giv > the parameter. jump2 cross-jumps the identical tails back into the one compare the
   target has, at `.L800710A4`. A `for (i = 0; i < arg4; i++)` loop over `arg5[i]` / `arg6[i]` is equivalent: loop.c
   gives the same pointer, offset giv and end compare (it scored 30 too).
2. In the centred arm, hold the width in the arms' shared result and accumulate the sum in the left edge:
   `var_v1 = measureTextWidth(...); temp_a0 = arg1 - (var_v1 >> 1); ...; temp_a0 += var_v1; var_v1 = temp_a0;`: 30 -> 0.
   The width joins var_v1's pseudo (12+ references), which now outranks the left edge (8 refs / 5 live, 4.80), so the
   width takes `$v1` and the left edge `$a0` as in the target.

Both steps are decomp-repair JSON rules (#4041): `extreme_update_tail_into_arms` and
`centred_width_result_accumulate`. From the skill's plain start, the chain is 195 -> 30 -> 0.

Failed experiments that would otherwise be repeated:

- `var_v1 += temp_a0;` (or `var_v1 = temp_a0 + var_v1;`, `(u32)` casts on either operand): 5. expand_binop swaps a
  commutative operation's operands so the first equals the target, giving `addu $v1,$v1,$a0` where the target has
  `addu $v1,$a0,$v1`. Summing into the other operand and copying (`temp_a0 += var_v1; var_v1 = temp_a0;`), or a block
  temporary (`{ s32 t = temp_a0 + var_v1; var_v1 = t; }`), keeps the order: 0.
- The width kept in its own local with the sum's operands swapped (`var_v1 = temp_v0 + temp_a0;`): 25 (only the
  operand order fixed; the width still loses `$v1` at 1.71 against 4.80).
- The width reused for the sum (`temp_v0 = temp_a0 + temp_v0`, a sum in a new local, or in the left edge only): 650
  to 780. The arms' sums then sit in different registers and the tails no longer cross-jump.
- `x = arg1 + (measureTextWidth(...) + 4)` as one expression: 669. fold-const reassociates it, and loop.c hoists `arg1 + 4`
  into an extra saved register.
- `left = (x < left) ? x : left;`: 465.
- `prove_chain --families all` on the saved best: no child of the first 400 improves on 90.

What is controlled evidence and what is one function:

One function. The priority arithmetic was read from `passes.py`'s greg table for each step. The expand_binop operand
swap is the documented behaviour of 2.7.2's `optabs.c`, and both spellings that avoid it scored 0.
