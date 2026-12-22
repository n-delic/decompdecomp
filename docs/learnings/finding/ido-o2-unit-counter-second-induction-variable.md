---
title: IDO -O2 gives an unrolled loop's second copy its own counter only when the value is a product of a unit counter
kind: finding
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: controlled
date: 2026-12-22
---

A 183-instruction N64 leaf that draws a disc into a 16x16 byte texture (two nested loops, `1 - (x*x + y*y)` clamped at 0,
times 255) and then fills a static `gDPLoadTextureBlock` list. The project builds with `-O1 -mips1`; this function is
`-O2 -mips2` (`ldc1`/`sdc1`, `bc1fl`, `beql`, filled delay slots). Saved best 18745 under the project's flags, 2375 under
`-O2 -mips2` after 65 attempts. Byte-identical in the app under
`ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul`, now this function's own profile.

**The loop.** The target runs the inner body twice a pass with two counters, `addiu $a2, $zero, -0x10` and
`addiu $a3, $zero, -0xE`, both stepped by 4, and tests the second (`bne $a3, 0x12`). The source is a counter by one whose
scaled value is used:

    for (j = 0; j < 16; j++, p++) { y = (f32)(j * 2 - 16) / (f32)16; ... *p = v * 255.0; }

uopt strength-reduces `j * 2 - 16`, unrolls by two and gives the second copy its own induction variable. Each edit undone
alone in the exact source, scored by the exact judge:

| spelling | score |
| :-- | --: |
| inner loop `for (j = -16; j < 16; j += 2)` with `(f32)j` (the second copy computes `j + 2` each pass) | 2005 |
| inner and outer loop so | 1955 |
| outer loop only | 25 |
| two counters and two body copies, as the target shows it (`j = -16, k = -14; k != 18; j += 4, k += 4`) | 1410 |
| `*p++ = E;` as the last statement, not `p++` in the header (the target steps first: `sb $t7, -1($v1)`) | 320 |
| `f32 d = 16.0f; .. / d` for `/ (f32)16` | 70 |
| `x = x * x;` before the inner loop for `y * y + x * x` in it (uopt hoists the product either way) | 65 |
| the seven display-list packets on a line each | 750 |
| their fourteen words stored by index, a line each | 810 |

**A division by a power of two.** `/ 16.0f` and `/ 16` become a multiplication by the reciprocal. `/ (f32)16` stays a
`div.s` and is a constant to uopt. A local holding 16.0f divides as well but is one more variable: the quotient and the
clamped value then swap `$f0` and `$f2`.

**The display list.** as1 schedules by source line. With all seven packets on one line, as the SDK macro expands, the
stores come out in the target's odd order, nearly last-first. The list written `D[0] = ..; D[1] = ..;` in ascending order
on one line is exact too, so the packet structs and the cursor do not matter, only the line does.

Failed experiments that would otherwise be repeated: declaration order, naming or not naming the squares, `register`,
`0.0 > v`, casts through `u32`, and reusing one local for x, y and the clamped value all compile to the same
instructions. The clamp as `?:` or in both arms of an `if` is worse (860 to 1992, from a source at 70). Locals for the texture's or the
list's address are worse (3660 and up, with the packets a line each): the record stores then go through `$at`.

What is controlled evidence and what is one function: the table is controlled (one edit undone at a time on the exact
source, the generated rule bringing each single-rule row back to 0). Why uopt numbers the registers so is a hypothesis;
the compiler has no source here.

decomp-repair #4533 has the rules: `literal_step_for_unit_counter`, `float_divisor_local_int_cast`,
`loop_square_into_inner_term`, and new sites in `counted_for_cursor_step_to_header` and `gbi_composite_macro_line_join`.
Folding the two written-out copies into one loop and sorting stores saved in scheduled order are on the repair list.
