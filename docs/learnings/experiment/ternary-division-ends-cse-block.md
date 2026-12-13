---
title: ternary division ends cse block
kind: experiment
compiler: SN64 GCC 2.7.2 (sn-n64-272-0001) -G0 -mips3 -O2
evidence: observation
date: 2026-12-13
---

What the function (or case) looked like and the exact compiler and flags:

A text-box drawing function in an N64 game (1071 instructions), `-G0 -mips3 -O2 -mgas -meb -mhard-float`. A
border block draws a shadow quad at `y + 0xE` / `y + 0x32`, calls a texture loader with arguments built from
`(border - 1) / 16`, then draws a fill quad at `y + 0xE` / `y + 0x2E`. The target recomputes `y + 0xE` after the
call (`addiu $a1, $s6, 0xe`); our build carried the shadow's `y + 0xE` across the call in a saved register.

The source change, and the measured result before and after (scores, the judge used):

- Calls do not split CSE's extended blocks (flow.c gives a CALL_INSN no block boundary), and the signed `/ 16`
  expands into `bge L; t += 15; L:`, a block CSE's skip_blocks walks around, so the value lives on across the call.
- Spelling the division as an if/else value, `q = border - 1; q = (q < 0 ? q + 15 : q) >> 4;` and passing
  `0x7E - q`, ends the block: the generated code is the same `bgez` shape, but the fill now recomputes `y + 0xE`
  after the call, as the target does. Measured with the app's fast judge: 13652 -> 14462 (u8 border),
  15432 (s32 border). It is the right CSE shape but loses alone, because the allocation around it moves too.
- A `do { } while (0)` around the call or the following commands does not stop that CSE: cse1 already merged the
  values (cse1 stops at NOTE_INSN_LOOP_END, but the merge happened before the fence), and cse2 (rerun after the loop
  pass) ignores LOOP_END notes. The `.cse` dump still shows the fill using the shadow's pseudo.

Failed experiments that would otherwise be repeated:

- `if (q < 0) q += 15; q >>= 4;` (an if without else) and an explicit if/else assigning a second variable:
  14572 / 14017, and neither ends the CSE block (the if-only form is still a skippable block).
- `% 16` for the low nibble: 14457. The ternary inline in the call arguments: 16717-16852.
- do-while fences around the fill's first command, around the call, or around the `B9` command: 13857-15482,
  and none ends the CSE.

What is controlled evidence and what is one function:

One function. Whether the ternary ends the block is visible in the `.cse` dump (passes.py) and in the final code;
the scores are this function's only. A repair that offers the ternary spelling would need the allocation fixed
in the same step to measure a gain here.
