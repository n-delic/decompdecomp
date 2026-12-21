---
title: An and-comma default index is a nested if/else with the inner test inverted (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

A 36-instruction N64 scene-message sender (KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`) that picks an index into an
`s16` table and passes the entry to a call. m2c wrote the choice as

```c
var_v0 = temp_a1 - 2;
if ((temp_a1 == 1) && (var_v0 = 1, (gColorIndex != 4))) {
    var_v0_2 = D_80142738 * 2;
} else {
    var_v0_2 = var_v0 * 2;
}
```

The saved best scored 15: three register rows. The target keeps the index in `$v0` throughout (`bne $a1,$v0; addiu $v0,$a1,-2`
and `beq $v1,$v0; addiu $v0,$zero,1`: reorg fills each delay slot from the branch's target arm, so `temp - 2` and `1` are
set only on the paths that use them) and scales it in place (`sll $v0,$v0,1`); ours kept `temp - 2` in `$a0`, set before
the `gColorIndex` load, live across the `li $v0,4`.

The source change, and the measured result before and after (scores, the judge used):

```c
if (temp_a1 == 1) {
    if (!(gColorIndex != 4)) { var_v0 = 1; } else { var_v0 = D_80142738; }
} else {
    var_v0 = temp_a1 - 2;
}
var_v0_2 = var_v0 * 2;
```

15 -> 0 (`fast_judge.py`, then the app's `compile_and_diff`). Each value is assigned in its own arm, so one pseudo carries
the index into the shared `* 2` at the join; the `j` after the `D_80142738` load takes the join's `sll` into its slot.
decomp-repair rule `and_comma_default_nested_index` (PR #3992) makes this child from m2c's form; no family did
(`prove_chain.py --families all`: 198 children, none below 15; `comma_assign_else_arm` covers only `||`).

Failed experiments that would otherwise be repeated:

- Nested if/else, the scale kept in each arm (`var_v0_2 = D_80142738 * 2;` / `var_v0 = 1; var_v0_2 = var_v0 * 2;`): 160,
  inner test inverted or not.
- Inner test as written (`if (gColorIndex != 4) v = D; else v = 1;`) with the scale after the join: 230 (`bnel` for the
  first test, the index in `$a1`).
- `v = temp - 2; if (temp == 1) { v = 1; if (gColorIndex != 4) v = D; }`: 225.
- Earlier agents: the subtraction alone moved into the else arm: 150; `var_v0 = 1` split into a nested `if`: 360.

What is controlled evidence and what is one function:

One function. The inner test's polarity deciding `bne` versus `bnel` and the arm order is the usual GCC 2.7.2 layout
rule (branch_polarity); that the join scale must be shared is this function's evidence only.
