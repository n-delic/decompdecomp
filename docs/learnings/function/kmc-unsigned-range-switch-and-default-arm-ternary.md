---
title: A case-range switch for m2c's (x < 3U) && (x != 0), and the default arm's choice as an inline ?:
kind: function
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

A 144-instruction N64 actor layout and blink handler (KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2). After a
flag call it reads a mode from a word's low nibble. Modes 1 and 2 lay out a rectangle, run a blink counter on two word
globals and end in a shared `refreshActorDisplay` tail. Every other mode lays out a second rectangle whose x is
`(mode == 9 ? 0x82 : 0xBE) - w / 2`. Every path returns 1. m2c's draft scored 5151, with
`if ((temp_a0 < 3U) && (temp_a0 != 0))`, two `goto` joins and `var_v0_3 = 0xBE; if (.. == 9) var_v0_3 = 0x82;`.

The source change, and the measured result before and after (scores, the judge used):

Written typed from the target (app judge, fast_judge), each step from the one before:
- Structured rewrite, `if (mode < 3 && mode != 0)` with an s32 mode: 1475. GCC folds the `&&` of two cheap compares
  into `slti; sltu; and; beqz`, where the target has `sltiu $v0, $a0, 3; beqz $v0, D; nop; beqz $a0, D`.
- `switch (*(u32 *)(p + 0x2C) & 0xF) { case 1: case 2: ... return 1; }`: the two branches, and `sltiu` needs the
  unsigned index (an s32 index gives `slti`). The default arm's `v = 0xBE; if (.. == 9) v = 0x82;` was still written
  as a statement, and jump.c turned it into a branchless store-flag sequence (`xori 9; sltu; negu; andi 0xBE;
  ori 0x82`): 2135.
- The choice written inline in the store, `p->x = ((flags & 0xF) == 9 ? 0x82 : 0xBE) - p->w / 2;`: 200. An
  assignment `v = c ? A : B;` as its own statement is converted like the `if` (2135 too). Inside the expression the
  target's `bne; li 0xBE (slot); li 0x82` survives.
- The last row (`sh 0xE` through `$s0` before `move $a0, $s0` instead of through `$a0` after it) went with either the
  value computed into a block local first (`s16 x = ...; p->x = x;`), or with the `flags` local dropped
  (decomp-repair `product_inline` found that from 200): 0.

Why the default arm reloads the flags word (`lw $a1, 0x2C`): it does so only when the reload lands in another
register than the case test's copy. When both got `$v1`, reorg's `redundant_insn` deleted the reload as already
computed on both paths into the label, and then `andi 0xF0` could be taken into the earlier delay slot.

Failed experiments that would otherwise be repeated:
- `if (mode < 3 && mode != 0)` in any order or width: the folded `and`, never two branches.
- The default arm as `v = 0xBE; if (c) v = 0x82;` or `v = c ? 0x82 : 0xBE;` as statements: jump.c's store-flag
  conversion (2135).

What is controlled evidence and what is one function:

One function. The rule that turns the range test into `switch (x) case 1: case 2: {` (decomp-repair
`unsigned_range_case_switch_head`) takes m2c's draft 5151 -> 4666. The library's `ternary_argument` wrote
`c ? A : B - e` (wrong precedence) on this draft, and that wrong child scored lower than the correct one (4456 vs
4621): it is on the repair list.
