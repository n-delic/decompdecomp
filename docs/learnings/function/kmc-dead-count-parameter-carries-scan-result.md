---
title: a back-scan's result lives in the dead count parameter, and the fill loop steps the scan's counter with -- (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

An N64 racing game's string helper, 36 instructions, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2` (the project's
profile, unchanged). It copies `n` bytes through a 256-entry byte table, scans back from the end for the last nonzero
byte (its index + 1 is the result) and fills the zeros after it with spaces. The target copies `n` into `$a3`
(`addu $a3, $a2, $zero`) and counts the copy loop down in `$a2`, the parameter's own register, then keeps the result in
`$a2` too (`addiu $a2, $a3, 1` in the scan's delay slots); every countdown is `move $v0, $a3; bgtz/blez $v0; addiu $a3,
$a3, -1`, the old value's copy tested. m2c fell back to gotos ("Flowgraph is not reducible": the copy loop's exit jumps
into the scan loop's test). The saved best (135, the m2c draft) had the result in a local of its own (`$a1`) and the fill
loop counting a copy `arg2 = var_a3 - 1`.

The source change, and the measured result before and after (scores, the judge used):

All scores are the app's judge (`fast_judge.py`, the match confirmed by `compile_and_diff`).
Structured, as written by hand: one counter `i = n` for the copy, `while (i-- > 0) *dst++ = T[*src++];`, the parameter
for the scan and the fill, `while (n-- > 0) { dst--; if (*dst != 0) break; }`, then **`i = n + 1;`** (the result in the
copy's dead counter), `while (n-- > 0) { dst--; if (*dst == 0) *dst = ' '; }`, `return i;`: **0**. The same with the
result in a local of its own (`ret = n + 1;`) is 170, whichever of the two loops counts on the parameter.
decomp-repair `param_loop_carrier` makes that last step from the 170 form (one child, `prove_chain.py`).

In m2c's goto form the same two facts give 0 without restructuring (135 -> 0): the return local renamed to the parameter
`arg2` (dead after the copy loop), and the fill loop `arg2 = var_a3 - 1; if (var_a3 <= 0) return R; do { ..; t = arg2;
arg2 -= 1; } while (t > 0);` written `if (var_a3-- <= 0) return R; do { .. } while (var_a3-- > 0);`. The fill loop alone
is 170, the rename with a fresh fill counter 130.

Failed experiments that would otherwise be repeated:

The copy loop's counter given the result local's name instead (`var_a2 = arg2 - 1; t = var_a2; var_a2 -= 1;`) with the
fill-loop edit: 170. The incoming parameter's own pseudo has to carry the result, not a local that only starts from it.
The fill loop's old value held in the scan's temporary (`var_v0 = var_a3; var_a3 -= 1; ... while (var_v0 > 0)`): 10, one
`addiu $a3, $v0, -1` per test; `var_a3--` in the tests is what gives `addiu $a3, $a3, -1`.

What is controlled evidence and what is one function:

One function; each score above is a single edit from the same base. No family of decomp-repair main (977fd671, 372
families, 167 children) improves the m2c goto form, and `clean_rewrite` leaves it unchanged: repair request
1797902602-aeeb asks for the rename and the countdown as one child on the goto form (`param_loop_carrier` fires only on
structured loops).
