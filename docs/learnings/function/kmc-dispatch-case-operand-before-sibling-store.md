---
title: A dispatch's second case operand read through the pointer the first case stores through is computed before the first case (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
families: case_operand_before_sibling_store, fence_open, m2c_field_offset_pointer_fold
---

What the function (or case) looked like and the exact compiler and flags:

A 59-instruction N64 display-list address patcher, `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2`. It walks 8-byte
commands from `start` to `end`; for opcodes outside three ranges it adds an offset to the low 24 bits of word 1 when the
opcode is 0xFD, and again when the opcode is 0xE1 and the next command's opcode is 4. The target loads, masks and shifts
the next command's word before the 0xFD test (`lw $v0, 4($t0); andi $a3, $t2, 0xff; and $v0, $v0, $t5; bne $a3, $t6;
srl $t1, $v0, 24`). m2c's draft (and the saved best, 620) read it inside the 0xE1 test, `if ((op == 0xE1) &
((((u32) M2C_FIELD(var_t0, s32 *, 4) & 0xFF000000) >> 0x18) == 4))`, so GCC computed it after the 0xFD case's store.
m2c also walked a second pointer, `var_t0 = var_a0 + 4; ... var_t0 += 8;`, and an earlier search had left
`do { } while (0)` fences and joined `var_t0 = var_a0 + 4; if (var_a0 < arg1) {` on one line.

The source change, and the measured result before and after (scores, the judge used):

The app's judge (`fast_judge.py`, confirmed with `setup.py try`):
- The whole compared operand, `next = ((u32) (M2C_FIELD(var_t0, s32 *, 4) & 0xFF000000) >> 0x18);`, computed before
  `if (op == 0xFD)` and the test written `(next == 4)`: 620 -> 210 (a function-wide local or a block-local, `s32` or
  `u32`: all 210). Decomp-repair rule `case_operand_before_sibling_store` (#4201).
- `var_t0 = var_a0 + 4;` inside the guard: 210 -> 110; the fences opened: 110 -> 60 (they gave the opcode's mask
  constant loop weight, so it took `$t3` where the target has it last, `$t5`).
- One pointer instead of two, which is what the game had:
  `for (p = start; p < end; p += 2) { op = (p[0] & 0xFF000000) >> 24; ... next = (p[2] & 0xFF000000) >> 24; if (op == 0xFD) { w = p[1]; p[1] = ((w + off) & 0xFFFFFF) | (w & 0x0F000000); } if ((op == 0xE1) & (next == 4)) { ... } }`: 0.
  `m2c_field_offset_pointer_fold` makes that step from 60 (or 160) by itself, but not while the init shares a line with
  the guard (repair request 1797917197-1ebc).

Failed experiments that would otherwise be repeated:

- Hoisting only the load (`s32 w = M2C_FIELD(var_t0, s32 *, 4);`, the mask and shift left in the test): 725, worse
  than not hoisting.
- The clean one-pointer form with the next opcode read inside the test: 635. The hoist is what matters.
- `prove_chain.py --families all` from the saved best: nothing in its 400-variant cap. None of the library's 162
  proposals (0.6.1131) improved 620.

What is controlled evidence and what is one function:

One function. The hoist was measured alone in both the scaffolded best (620 -> 210) and the clean form (635 -> 0).
