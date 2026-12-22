---
title: An IDO -O1 display-list frame builder, its table reads in a block of their own and one 64-bit copy (1572 -> 0)
kind: function
compiler: ido-5.3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 486-instruction N64 frame builder of a puzzle game: it picks the frame's display-list cursor and top from two
tables, writes 16 two-word packets through a global cursor, runs two counted loops and sends the task. The saved best
(1572) had a frame 8 bytes too large and had been worked on for days as a frame problem.

The source change, and the measured result before and after (scores, the app's judge):

| edit, each on top of the ones before | score |
|---|---|
| saved best | 1572 |
| `temp = &packet->w0; cursor += 8; *temp = W0;` written as the plain store, the local gone (the 8 frame bytes) | 1597 |
| the first two packet locals declared in the order of their homes | 1735 |
| the first packet's words after the cursor step, word 0 first, like the other packets | 2160 |
| the cursor's copy a plain read, not `*((u8 **)&cursor)` | 2865 |
| `cursor = heads[i]; top = tops[i];` in a `do { } while (0)` | 215 |
| `G0 = p->w60; G1 = p->w64;` as one `s64` assignment, G0 declared `s64` | 120 |
| both loops as `for (i = 0; i < n; i++)`, the reset inside the arm | 20 |
| the scissor packet's four statements on one source line | 0 |

- The tell of the block: the target stores the cursor and loads it straight back (`sw $t4, %lo(gfx)($at)`, then
  `lw $t6, %lo(gfx)($t6)`). At -O1 the stored value stays in its register until the basic block ends.
- The tell of the 64-bit copy: both words are loaded before either is stored. The same record field is later cleared as
  a doubleword (`addiu $t0, $zero, 0; addiu $t1, $zero, 0`).
- The tell of the `for` inside the arm: `beqz; nop; sw $zero, i($sp)`. With the reset before the `if` as well, the
  assembler fills the slot.
- The tell of one line: two `lui`s swapped at a packet's start. All 16 packets on one line each also judge 0.

decomp-repair: `table_cursor_first_packet_block` (1572 -> 221 in one child), `pre_step_do_while_counted_for` and
`packet_statements_line_join` are new rules; `ido_sp_declaration_order` was there; the 64-bit copy
(`pointer_word_pair_wide_copy`) is on the repair list.

Failed experiments that would otherwise be repeated:

- From the finished C: without the `do { } while (0)` 2620; the two locals the other way round 6; `*(s64 *)&G0 = ..` with
  G0 left `s32` 800; the two word statements 235.
- For the block, with the packets in order: the top as an array element 3630; the table and globals typed as pointers
  or a packet struct 2865; both stores on one line 2640; `*(void **)&cursor` 2160. `if (1) { }` does the same as the `do` (215).
- A block that declares the packet's local (`{ u8 *g = gfx; .. }`) does not end the basic block here: 3098 on every
  packet, though it does under `-g3` (rule `ido_packet_declared_scope`).

What is controlled evidence and what is one function:

One function. That the block was a macro's body in the game's source is a guess; only its effect is measured.
