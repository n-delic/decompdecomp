---
title: A signed /4096 passed to a short formal is one division, not m2c's sign-bias block
kind: function
compiler: sn-n64-272-0001 -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-05
---

What the function (or case) looked like and the exact compiler and flags:

A 165-instruction N64 object updater (SN GCC 2.7.2, `-G0 -mips3 -O1`), saved best 15 with three register rows in its
tail: target `subu $v0; bgez $v0; move $a2,$v0; addiu $a2,$v0,0xfff; sll $a2,4; sra $a2,16; ... jal; move $a1,$a2`,
ours the same with the product in `$a2` and the copy in `$v0`. m2c had written the division as
`t = v; if (t >= 0) { t = v; } else { t = v + 0xFFF; } t = t * 0x10; t >>= 0x10; g(obj, t, t);` with `v` built by
`a = x * 5; v = a * 15;`, and the callee declared `(void *, s32, s32)`. The callee's matched C takes `(void *, s16, s16)`.

The source change, and the measured result before and after (scores, the judge used):

Three edits, judged with fast_judge (the app's judge) and confirmed by `compile_and_diff` (0, byte-identical):
1. the callee prototype from its matched C: `void g(void *, s16, s16);`
2. the other call to it, `t = h() * 0x4B0; g(obj, 0x4B, t >> 0x10);`, as `t = h() * 75; g(obj, 0x4B, t >> 12);`
   (equal once truncated to 16 bits; with the narrow formal, `* 0x4B0 >> 16` leaves the product in `$v0`);
3. the tail as `t = x * 75 / 4096; g(obj, t, t);` (or `x * 5 * 15 / 4096`).
Alone: (1) 30, (1)+(2) 15, (1)+(3) 10, (3) without (1) 270; all three 0.

Why (read in cse.c / global.c, SN 2.7.2 source): every user spelling of the block has a copy `c = v` between two user
variables. cse's `make_regs_eqv` makes the copy canonical (it lives past the block and past `v`'s last use) and the
"copy of the previous insn's result" swap puts the product straight into the copy's register; without the early copy
(an `if/else` copy) the two do not conflict, `hard_reg_preferences` are merged through the dying copy and both land
in one register (`bltzl`) or the product takes the argument copy preference (`$a1`). The division's own sign-bias
temporary is a compiler pseudo, so none of that happens and the target's `move` survives. A minimal harness (a struct
with the two fields and the call) reproduced it in a second with `compile_snippet.py`; `x = v * 75 / 4096; g(o, x, x);`
is the only spelling of 8 that gave the target's block.

Failed experiments that would otherwise be repeated:

About 150 judged spellings of the block with the wide prototype (ge/lt arms, the early copy, ternaries, `(s16)` casts,
`s16` locals, goto arms, do-while(0) fences, other local names for the product and the result, a dead statement
between product and copy): 15 at best. Profile probes (`-mips2`, `-G8`, `-mfp32`, `-fno-strength-reduce`,
`-fexpensive-optimizations`): no better. prove_chain `--families all` (400 and 1500 judged, `--combine 8`): 15.

What is controlled evidence and what is one function:

One function. The three-edit combination is now decomp-repair `narrow_sign_bias_divide_call` (the block plus its
single-use dividend chain folded into one division, the callee's formals at those positions narrowed to `s16`, the
callee's other `x >> 0x10` arguments respelled), which reaches 0 from the saved best in one step;
`narrow_sign_bias_divide` is the always-faithful `(s16) (x / 4096)` child.
