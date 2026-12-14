---
title: A pivot-first compare tree is a switch, and m2c drops the values returned in its delay slots
kind: finding
compiler: SN64 GCC 2.8.1 (sn-n64-281) -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: verified
date: 2026-12-14
---

What the function (or case) looked like and the exact compiler and flags:

A 39-instruction state predicate in an N64 bowling game (the function's own SN 2.8.1 profile above). The target loads
the state word and tests `beq v, 2` first, then `slti v, 3`, then `beq v, 3` (with `move $v0, $zero` in its delay
slot and a `j` to the shared `jr $ra`) or `bltz v`: GCC's balanced compare tree for a switch with too few cases for a
jump table, pivoting on the middle case. m2c reads it back as an `if` nest:

```c
if ((t = *p) != 2) {
    if (t >= 3) {
        if (t == 3) { return; }      /* m2c lost the value: the target returns 1 */
    }
    if (t >= 0) { *q = G; *p = 2; return 1; }
    return 0;
}
...case 2's body...; return *p == 3;
```

and the `arg0 == 0` exit came out as `return arg1;` (a pointer, in an `s32` function) where the target's `$v0` is 0.

The source change, and the measured result before and after (scores, the judge used):

`fast_judge.py` (the app's judge), then the app's `compile_and_diff`:
- saved best (the m2c nest above): 545;
- the nest with both returns fixed (`return 1;`, `return 0;`): 685, worse;
- the switch with m2c's returns kept: 340 (`return 0;` exit) / 345;
- `switch (*p) { case 0: case 1: ...; return 1; case 2: ...; return *p == 3; case 3: return 1; } return 0;` with both
  returns fixed: 0, byte-identical (app verdict: matched).

GCC builds the compare tree from the case set (`stmt.c` `balance_case_nodes`), not from the tests the source writes,
so no ordering or polarity of the `if` nest reaches the target's tree (hypothesis from the measurements: the hand
`if` chain scored 1920). The return fixes and the switch only pay off together.

decomp-repair `pivot_range_tree_switch` rewrites the m2c nest (pivot `!= K`, optional `>= K+1` block of `== C` arms,
`>= L` low range, default) as the switch and offers each of the function's own literal returns for a bare `return;` or
a returned pointer parameter in an integer function, as combined children.

Failed experiments that would otherwise be repeated:

Every library family on the saved best (287 of 372 fired nothing useful; best child 545), with and without the target
asm: none rewrites this nest (`guarded_range_switch` wants `if (v < N) {..} else if (v < M)`, `embedded_if_tree_switch`
and `compare_tree_*` other tree shapes), and no family fills `return;` from the function's other returns.

What is controlled evidence and what is one function:

One function. The 545 -> 0 path and the intermediate scores are measured; the `balance_case_nodes` explanation is a
hypothesis consistent with them.
