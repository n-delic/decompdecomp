---
title: KMC GCC 2.7.2 adds a subscript's index sum index first; (p + x)[C] puts the base first
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

An N64 menu screen of 432 instructions (gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2). It runs a first-call setup, then
calls a volume-bar fade. It draws centred strings from per-page tables and a status line for one or two save slots,
then reads three buttons. Its saved best was m2c's draft at 8458: gotos for a fall-through `switch`, the strings in
`var_a0`/`var_a2` locals, the shared `jal` of every arm written once.

The source change, and the measured result before and after (scores, the judge used):

1. Rewritten typed from the target, in the style of the matched drawers beside it (`drawMenuPageItems`,
   `drawOptionsPage`): `s16 getCenteredTextX(s32, s16)`, `labelX = 0xA5` and `rowY` as `s32` locals, and the page table
   as `s32 T[][4]` walked by `for (i = 0; T[gMenuPage][i] != 0; i++)`. Each arm makes its own whole
   `applyValueByMode(getCenteredTextX(S, labelX), rowY, S)` call: jump2 cross-jumps their common `jal` into one. The
   ternaries are `func_8006B180(G != 0 ? 0x13 : 1)` (`sltu; negu; andi 0x13; ori 1`). The fall-through `switch` has
   cases 0, 1, 2 and 4. This scored 160 at the first compile, the frame (0x50) already right.
2. The four remaining blocks of register rows were the `switch` arms, `p[p[0x3FE] + 0x40A] = D + 1;` with `p` an
   `s8 *` global. Ours had `lb $v1, 0x3fe($a0); addu $v1, $v1, $a0; sb $v0, 0x40a($v1)` and the target has
   `lb $a0, 0x3fe($v0); addu $v0, $v0, $a0; sb $v1, 0x40a($v0)`. Written `(p + p[0x3FE])[0x40A] = D + 1;`, the base
   is added first. Each arm alone: 160 -> 120. All four: 0 (fast_judge, then the app's compile_and_diff: matched).

decomp-repair rule `subscript_sum_base_first` (#4722) writes step 2 from step 1's C.

Failed experiments that would otherwise be repeated:

- `*(p + p[K] + C)` and `*((u8 *) p + p[K] + C)` are also 0. `*(p + C + p[K])`, `p[C + p[K]]` and `((u8 *) p)[p[K] + C]`
  stay at 160: only a sum with the base and the index first moves the registers.
- A block-local `u8 v = D + 1;` before each store, the subscript left index first: 60. Closer, but it moves only the
  value's register; the sum stays index first.

What is controlled evidence and what is one function:

One function, four sites of the same shape, each measured alone and together with the exact judge. That `(p + x)[C]`
changes the operand order of the address `addu` is read from the compiled code; which pass decides it (fold or the
RTL expansion of the sum) is a hypothesis.
