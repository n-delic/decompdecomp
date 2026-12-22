---
title: A 2D normalize's global operand is the result local read before the sqrtf call, divided in place (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 60-instruction N64 heading-matrix setter, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`. It reads one float global
(negated when a byte flag is set), normalizes it with a second float global through `sqrtf` (the matched callee is
`__builtin_sqrtf`: inline `sqrt.s`, `c.eq.s` and the errno call), falls back to (0, 1) when the length is below
0.001, and stores a 3x3 rotation into the record its argument points to. The target loads the second global into
`$f22` before the call (`lwc1 $f22; mul.s $f0, $f22, $f22`), saves `$f22` in the prologue (frame 0x28), and after
the call tests with `bc1fl` whose slot holds `div.s $f20, $f20, $f4`, the other division at the branch's target:
both divisions write their own operand's register.

m2c's draft (autopilot's saved best, 1292 after 24 attempts):

```c
temp_ft0 = sqrtf((var_fs0 * var_fs0) + (D_800EC4E8 * D_800EC4E8));
if (!(temp_ft0 < 0.001f)) {
    var_fs0_2 = var_fs0 / temp_ft0;
    var_fs1 = D_800EC4E8 / temp_ft0;
} else {
    var_fs1 = 1.0f;
    var_fs0_2 = 0.0f;
}
```

Reading the global twice gives it no saved register (frame 0x20, the second read after the call), and the split result
locals make the divisions write new registers.

The source change, and the measured result before and after (scores, the judge used):

The C written from the target matched at once (app fast judge 0, then `compile_and_diff`: matched):

```c
y = D_800EC4E8;
len = sqrtf(x * x + y * y);
if (len < 0.001f) {
    y = 1.0f;
    x = 0.0f;
} else {
    x /= len;
    y /= len;
}
```

Taken apart against the m2c draft (app fast judge, the function's own profile):

| edit | score |
| --- | --- |
| m2c draft | 1292 |
| global read once into a local before the call | 945 |
| + the test written `len < eps` first (fallback arm first) | 250 |
| + both divisions in place, no flip | 705 |
| all three | 0 |
| m2c's own `var_fs1` as the global's local, flip, `x` in place with `var_fs0_2 = var_fs0;` after the `if` | 0 |

The last row is what decomp-repair rule `float_normalize_global_local` (#4253) writes from the draft in one child.

Failed experiments that would otherwise be repeated:

- The library's chain does not reach it. From the draft the app's `prove_chain` (pinned v0.6.716, every child judged)
  takes `branch_orientation` 747 and `compare_load_weight` 607 and stalls; decomprepair 0.6.1136's `propose` stalls at
  747. `global_read_local` takes only integer externs read again after pointer stores.
- Given the global's local (945), the greedy chain takes the flip first (250); `float_local_merge` then offers no merge
  and the app's chain goes on to 55 (`compound_operand_split`) and stalls. From 945, `float_local_merge` (in place,
  705) followed by `branch_orientation` is 0: the order matters, which is why the rule emits all of it as one child.

What is controlled evidence and what is one function:

One function. The scores are each measured with the app's judge; the reading of the registers (a global read once is
one pseudo live across the call, so global.c gives it a callee-saved float register) is a hypothesis from the
target's code, not checked in the allocator's dumps.
