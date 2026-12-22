---
title: A stepped y passed to s16 parameters is a biv set at the top; a frame table copied by block move is a struct assignment (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 179-instruction N64 menu drawer, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`, frame 0x150. It copies a 0xF0-byte
table of six 0x28-byte spawn records from rodata into its frame (a loop of four `lw`/four `sw`, `addiu $t1, $a2, 0xF0;
bne`), spawns them once behind a flag, prints a header line, then draws five rows: a colour chosen by
`(i == a2) | (i == a3)` (`xor; sltiu; or; beqz` with `li $a0, 1` in the slot), the row number, a 12-byte name and three
fields of one packed word (`>> 26`, `(w << 6) >> 20`, `& 0x3FFF`), each field formatted with a format string picked by
`< 10`. The row's y sits in `$s4` as `y << 16` (`addiu $s4, $zero, 0x8C` in the prologue, `sll $s4, $s4, 16` before the
loop, `lui 0xF; addu` per row, `sra 16` at the calls).

The source change, and the measured result before and after (scores, the judge used):

The app's judge (fast_judge, then `compile_and_diff`). Saved best 5904 (m2c's draft with a copy loop and the giv
`var_s4 = 0x8C << 0x10`).
- A typed rewrite: the table as `SpawnTable spawns; spawns = D;` (a struct of six records), `char buf[16]` with an
  unused `char pad[16]` declared above it (the target's buffer is at `sp+0x20`, the outgoing area ends at 0x10), the
  records as `{ char name[12]; u32 time; }` read with explicit shifts (`time >> 26`, `(time << 6) >> 20`,
  `time & 0x3FFF`: unsigned bit-fields give `srl 14; andi 0xFFF` instead), `y = 0x8C; ... y += 15;` passed to `s16`
  parameters: 5784.
- The colour and both format pickers as a call in each arm (`if (c) f(0x13); else f(1);`, `if (v < 10) sprintf(buf,
  A, v); else sprintf(buf, B, v);`): 700. jump2 cross-jumps the `jal`s; with one call and a chosen value the colour is
  computed without a branch (`negu; andi 0x13; ori 1`) and the format pickers lose the target's two-arm `j` layout.
- `y = 0x8C;` moved from just before the loop to the function's top: 0. loop.c builds the giv's start from the biv's
  register (`sll $s4, $s4, 16`) only when the biv's initial value is set outside the loop's preheader; set just before
  the loop it folds to `lui $s4, 0x8C`.

Each piece reverted alone in the exact source: the copy loop instead of the struct assignment 2090, the giv
`y = 0x8C << 0x10; .. y >> 0x10 ..; y += 0xF0000;` 360, no pad 2958.

Library: from the 5784 rewrite `prove_chain --families all` reaches 0 alone (`ternary_call_arms` twice,
`index_zero_in_declaration`, `selected_argument_call_split`). decomp-repair #4638 extends
`m2c_block_move_staged_word_struct_copy` to m2c's source-first cursors and the goto loop (saved best 5904 -> 5429, m2c's
structured draft 6858 -> 5429). The giv written back as its biv has no family (all 945 children of the 360 source
scored, none better): repair request 1797972443-252f.

Failed experiments that would otherwise be repeated:

- Unsigned bit-fields `u32 min : 6; u32 sec : 12; u32 frac : 14;` for the packed word: GCC extracts the middle field as
  `srl 14; andi 0xFFF`, not the target's `sll 6; srl 20`.
- Without the 16-byte pad the buffer moves to `sp+0x10`, `&buf` is rematerialised at every call and the frame is 0x18
  bytes short (2958 from the match). `frame_gap_scaffold` gets 5 from there only with `buf` as a scalar.

What is controlled evidence and what is one function:

The single-edit reverts (2090, 360, 2958) and the 700 -> 0 init move are controlled on this one function, each from the
exact source. The pad is scaffolding the match relies on (an unused local that sizes the frame); the rest is ordinary C.
