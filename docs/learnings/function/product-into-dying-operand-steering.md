---
title: a product written back into its dying operand takes the operand's register
kind: function
compiler: SN GCC 2.7.2 (sn-n64-272-0001) -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-05
---

What the function (or case) looked like and the exact compiler and flags:

An N64 racing game's steering/sound-pitch function (138 instructions, one `void *` parameter, two calls pairs),
SN GCC 2.7.2 `-G0 -mips3 -O1`. The saved best sat at 20 with four register rows: the target computes
`lh $s1,0x222($s0); mult $s1,$a0; mflo $s1` and tests `$s1`, the draft put the product in `$v0`.

The source change, and the measured result before and after (scores, the judge used):

`var_s1 = *(s16 *)(p + 0x222); temp = var_s1 * *(s32 *)(p + 0x1F4); v = temp; if (temp < 0) v = temp + 0xFFF;`
became `var_s1 = var_s1 * ...; v = var_s1; if (var_s1 < 0) v = var_s1 + 0xFFF;` (`var_s1` is next written by
`var_s1 = v >> 0xC`). Alone: 20 -> 175 (the product is in `$s1`, but the parameter and `var_s1` swap `$s0`/`$s1`
everywhere). Then `loop_goto_form` on the later `do { if (...) {...} } while (0);` block: 175 -> 0 (fast_judge and the
app's compile_and_diff). Two edits that only help together; `prove_chain --families all` found the second step at once.
The first is now the decomp-repair family `result_into_dying_operand`.

Failed experiments that would otherwise be repeated:

The same rewrite without the `do { } while (0)` around `v = ...` also scored 175; the swap is decided by the later
block's form, not by that wrapper.

What is controlled evidence and what is one function:

One function; the matched source keeps scaffolding the earlier sessions left (`do { } while (0)` wrappers and an
`if (0) goto` from `loop_goto_form`).
