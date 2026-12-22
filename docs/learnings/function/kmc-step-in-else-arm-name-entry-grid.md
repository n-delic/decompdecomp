---
title: A KMC name-entry grid: the column step in an else arm, a chain arm's own return, and switches for the button keys
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 421-instruction N64 name-entry screen update (KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2`): it draws a player line, a
title and the name, then a loop of 36 keys, 9 a row (`sprintfFormat(ch, "%c", table[i])`, the cursor's key
in another colour, `(i + 1) % 9 == 0` starts a new row), three buttons below them (cursor -3, -2, -1), then moves the
cursor on four pad bits and handles the confirm button (type a key, space, delete, done). The saved best was m2c's goto
draft at 5440. A matched twin in the same game (another keyboard, keyUp/keyDown tables) gave the types: the pad words
are `u16` at a `0x30` stride (`*(u16 *)((u8 *)&D + player * 0x30)`) and the key table is `u8 *`.

Target idioms that named the source:
- `addiu $s7, $zero, 0xA5` once, and the row reset `addiu $s2, $s7, -0x36` in the loop: a local `cx = 0xA5` used for the
  centred lines (cse turns those into the literal) and `x = cx - 54` at the reset, which cse cannot fold across the
  loop's back edge.
- `lhu`/`lbu` where m2c read `lb`/`lw`: the types above.
- `lui; addiu` of three rodata strings in source order (a `%d` format, a 15-character title, `"%c"`), and a 16-byte word
  copy: string literals, and `strcpy(text, "<title>")` (GCC's builtin expands it to the block move).
- For negative cursors, `beq -2` first, then `slti -1` and `beq -3` / `beq -1`: GCC's balanced tree for a three-case
  `switch` inside `if (cur < 0)`; the -2 body sits after the tree, so `case -2` is written first.
- The confirm handler's `case -1` test is shared (cross-jumped) with the `len == 10` arm's: that arm was a two-case
  `switch` too.

The source change, and the measured result before and after (scores, the judge used):

The app's judge (`fast_judge.py`, confirmed with `compile_and_diff`). From the first typed rewrite (6235: unaligned
`char` copy source) to 0:
- aligned copy (literal + `strcpy`, or an aligned extern): 3835;
- switch case order `-2, -3, -1` (also `switch_case_order`): alone 3055; the down ladder from its upper bound
  (`else if (c >= 0x21) -1; else if (c >= 0x1E) -2; else -3`): alone 3345; `return 0;` at the end of the typed-key arm
  (so jump.c does not cross-jump its `len += 1; name[len] = 0;` into the space case's identical tail): alone 2880;
  all three 810;
- the `len == 10` arm as `switch (cur) { case -2: ..; break; case -1: ..; return 1; }`: 400;
- `for (i = 0, x = cx - 54; i < 36; i++)` (counter set first): 340;
- the column step in an else arm, `if ((i + 1) % 9 == 0) { x = cx - 54; y += 12; } else { x += 12; }`: 0. With the step
  before the `if`, cse's skip-blocks path follows the branch around the reset block and knows `i + 1` at the loop's
  `i++` (`move $s0, $a0`, target `addiu $s0, $s0, 1`); the else arm's join label stops it, and reorg steals the step
  into the `bne` delay slot, so the layout is the target's. The same edit fixed the player/row registers (`$s3`/`$s4`):
  their priorities were 0.1229 and 0.1237 (sched's recomputed live lengths), one insn apart.
- Writing `y + 30` at the three button calls instead of a `s16` local is also 0 (the submitted source).

decomp-repair #4616 makes the last four steps library rules (`step_reset_in_then_into_else`, `chain_arm_final_return`,
`literal_init_into_for_header` and `else_if_equality_chain_switch` extended); each child is the hand edit and judged the
score above. The ladder reorder needs an integer-compare rule guard: repair request 1797969436-591f.

Failed experiments that would otherwise be repeated:

- Spellings of the loop (`while`, `do`/`while`, `!((i + 1) % 9)`, the colour as `(-(c == i) & 0x13) | 1` or an
  `if`/`else` on a local): identical instructions, all 340.
- `++i % 9 == 0` or `i++; if (i % 9 == 0)` in the body: 405; `i % 9 == 8`: 711.
- `y = 0x7D;` before `cx = 0xA5;`: fixes the registers (220) but puts the two constant loads in the wrong order.
- The `len == 10` arm as `if (cur == -2) .. else if (cur == -1) ..`: 810 (its `-1` test is not shared with the switch's).
- From the 340 state the permuter reached 0 only with `dead_loop_length` (five dead `u8` counters and an empty else arm
  with one of them): the else arm is what mattered.

What is controlled evidence and what is one function:

One function, verified by the app's judge. The else-arm step is controlled in the sense that the rule's child, applied
to the 340 source, is exact, and undoing only it brings back `move $s0, $a0` and the register swap.
