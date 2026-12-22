---
title: IDO -O2 text drawer with a width and an alpha parameter, exact from its matched sibling, and from m2c's record-view draft in six library steps
kind: function
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 146-instruction N64 text drawer beside the one in `ido-o2-text-drawer-returned-cursor-from-draft.md`: the same loop, plus two parameters that
get a default (`if (width <= 0) width = 0x130; if (alpha <= 0) alpha = 0xFF;`), an alpha in the colour word and a right edge compared with
the width. The project's default is `-O1 -mips1` (saved best 10933). `bnel`, filled slots and globals' addresses in `$s0`..`$s7` say `-O2 -mips2`.

The source change, and the measured result before and after (scores, the judge used):

The matched sibling's C with the two defaults and the compare changed was 0 on the first compile (`fast_judge.py`), then 0 in the app: 24282 under
`-O1`, 0 under `-O2 -mips2` with ido-5.3 and ido-7.1 alike.

From the app's m2c draft (4270 under `-O2 -mips2`), what each change is worth when it alone is left out of the exact result:

| left out | score |
|---|---|
| one packet pointer and one cursor step a command | 4605 |
| the step on the cursor parameter itself, not on a copy | 2035 |
| the default assigned to the parameter itself | 570 |
| `r << 24` as `(r & 0xFF) << 24` | 390 |
| the string stepped as the parameter, not a copy | 335 |
| each packet on one source line | 270 |
| `v = G + 8; G = v; if (v >= w)` as `G += 8; if (G >= w)` | 130 |
| `s << 21` as `((s << 5) & 0xFFFF) << 16` | 130 |
| pen X reset before pen Y is stepped | 50 |

The library now makes all of them, each step better than the last: `m2c_packet_run_param_cursor` 1200, `gbi_packet_macro_words` 905,
`frame_copy_local_fold` 710, `m2c_defaulted_parameter_in_place` 140, `global_masked_step_tested` 50, `identical_statement_comove` 0.

What failed on the way, so nobody repeats it:

- The rules made for the sibling gave no packet child here: this draft names its fields through record views (`((Rec_F_arg0 *) arg0)->m8`), not
  `M2C_FIELD` or a cast. A rule that reads m2c's field accesses has to take all three spellings.
- The operand order of the texture words goes with the spelling. Read as record members, m2c's own order (T | S; y | opcode | x) is exact and the
  macro's order scores 55 (T, S) and 1455 (corner, judged at 320). Read through casts, only the macro's order is exact (870 -> 55 -> 0).
- The mask on the colour word cannot be told from the instructions: the only sign is that every later `$tN` is one further on.

What it says about the compiler (or "one case, not a rule"):

A parameter given a default stays in its argument register until it is stored once in its home (`addiu $a2, $zero, 0x130; ... sw $a2, 0x48($sp)`)
and the loop reads the home (`lw $t4, 0x48($sp)`). m2c names the register's value and the home as two variables; when the copy back is lost, as in this
draft, the program is wrong as well as different: the loop compares with the parameter before its default.

The guard or repair that came out of it (`families: a, b` names the library families that write this fix, so the brief can say what to run):

families: m2c_packet_run_param_cursor, gbi_packet_macro_words, m2c_defaulted_parameter_in_place, frame_copy_local_fold, global_masked_step_tested, identical_statement_comove

decomp-repair #4437.
