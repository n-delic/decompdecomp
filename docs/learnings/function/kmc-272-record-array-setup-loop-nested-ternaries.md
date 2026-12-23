---
title: A record-array set-up and update loop: nested ternaries let the counter be eliminated
kind: function
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2
evidence: controlled
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

A 1646-instruction N64 menu function: a set-up loop over 17 records of 0x64 bytes beside a table of 0x34-byte rows, a
second loop with a `switch` on each record's state (a jump table), then button handling with nested switches. The saved
best was m2c's draft with gotos and one symbol per field (97143).

The source change, and the measured result before and after (scores, the judge used):

A rewrite typed from the target (two record arrays, `for (i = 0; i < 17; i++)`, nested `switch`, `||` chains) was 32925
at the first compile, then 21210, 3176, 980, 950 and 0 (isolated judge, 0 confirmed by the app). What each shape is
worth, undone alone in the exact source:

- `(i != 0 && i != K) ? A : 0.0f` for nested conditionals `(i != 0) ? ((i != K) ? A : 0.0f) : 0.0f`: 11735. GCC joins two
  simple tests into `sltu; xori; sltu; and; beqz`. That reads the counter outside a branch, so loop.c keeps it. With two
  branches the counter goes, and the target's `sll; addu; sll; addu; sll; addu; beq $s2, $v0` is loop.c computing the
  pointer to compare for `i != K`, with K in a saved register. It is not a pointer comparison in the source.
- `if (i != K) { R[i].m = A; } else { R[i].m = 0.0f; }` for one store of a conditional: 2730. In the `else` arm GCC knows
  the counter and stores to a constant address; the target keeps `addu $at, $at, $s1; sw $zero`.
- `if (R[i].d == 0) { WORK } else { R[i].d--; }` for the count-down first: 2196. The arm met first decides which symbol's
  address is hoisted, and which addresses are made from it.
- `G & 0x300` for `(G & 0x200) || (G & 0x100)`: 440. The joined test reads `G` anew, so the body's `G & 0x200` loads again.
- `for (k = 16; k >= 0; k--) { R[k].m = 1; }` for the same loop over the byte offset: 950, or 980 with a counter an earlier
  loop also uses. The target steps and tests only the offset (`addiu $v0, $v0, -0x64; bltz; nop; j; nop`).

Three more, not undone one by one. Button bits tested one at a time with `&&` on a `u16` member of a word-aligned record are
joined into `lw; and; bne` masks, except `& 1`, which stays `lhu; andi`. Settings read through `lui; addiu; lw 0(reg)` are
members of one record. Four bytes written with word inserts (`and; or; sw`) in one arm and `sb` in the others are the same
statements on a union of the bytes and a `u32`: only its alignment matters (a plain byte record: 3735).

Failed experiments that would otherwise be repeated:

The count-down loop as `while (1)` with a `break`, `while (k--)`, `do`/`while`, `k != -1` or a `goto` loop: 605 to 1350.
Without the unused 0x20-byte local below the colour word only the frame rows differ (44).

What is controlled evidence and what is one function:

The five scores above are controlled: decomp-repair #5070's rules (`and_ternary_constant_else_nested`,
`element_member_arm_store_ternary`, `zero_test_body_else_countdown_first`, `halfword_two_button_mask_or`,
`countdown_member_fill_byte_offset`) each go from the undone source to 0, and all five undone together go 18241 -> 6066 ->
3616 -> 1420 -> 980 -> 0. That the original used these spellings is one function's evidence.
