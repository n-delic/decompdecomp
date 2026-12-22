---
title: m2c's guarded countdown with a step temporary is a post-decrement while (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 20-instruction N64 leaf (`gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2`) that adds a delta to a record's word
(when a signed byte flag is not negative) and to each of a `u16` count of words after it. The target keeps the count in
one register and tests a copy each time: `lhu $a2, 0x20($a0)` ... `move $v0, $a2; blez $v0; addiu $a2, $a2, -1`
before the loop, `move $v1, $a2; addiu $a2, $a2, -1; ...; bgtz $v1` in it. m2c's draft (the saved best, 115) had

```c
var_a2 = temp_a2 - 1;
if ((s32) temp_a2 > 0) {
    do {
        temp_v1 = var_a2;
        var_a2 -= 1;
        *var_a0 += arg1;
        var_a0 += 1;
    } while (temp_v1 > 0);
}
```

which loads the count into `$v1` and tests it there (`blez $v1`), the `move` missing.

The source change, and the measured result before and after (scores, the judge used):

Only the loop, written as the `while` GCC rotated: `while ((s32) temp_a2-- > 0) { *var_a0 += arg1; var_a0 += 1; }`
(also without the cast; the unused `var_a2`/`temp_v1` declarations may stay). 115 -> 0 in the app's judge
(standalone `fast_judge`, then `compile_and_diff`). A clean rewrite with an `s32 n` from the `u16` field and the same
`while (n-- > 0)` was also 0. decomp-repair rule `guarded_countdown_step_temp_while` (#4060) offers the edit as one
child; `guarded_loop_while_collapse` covers the other m2c spelling (`if (n > 0) { i = n - 1; do { .. } while (i-- > 0); }`).

Failed experiments that would otherwise be repeated:

- Keeping m2c's `var_a2` as the counter (`var_a2 = temp_a2; while (var_a2-- > 0)`): 115, unchanged.
- The count declared `u16` with `while (n-- > 0)`: 900. A `for (i = 0; i < n; i++) p[i] += d;`: 1560.
- None of the current library's 73 children for the saved best (main at 15e28a4d) and none of 400 judged of the app pin's
  (0.6.716) 541 moved it.

What is controlled evidence and what is one function:

One function. The edit is a single step, so the rule's child is the whole match here; that `while (n-- > 0)` keeps the
counter in one register with a copied test is GCC 2.7.2's loop rotation (the test copied above the loop), not checked
in the compiler source.
