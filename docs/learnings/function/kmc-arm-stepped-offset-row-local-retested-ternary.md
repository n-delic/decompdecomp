---
title: A pad offset stepped in both arms is the counter's product, a page table's row is a local, a re-tested value is a ternary argument (KMC GCC 2.7.2 -O2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 199-instruction N64 menu update (KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`, the function's own profile). It closes
the panel when given 0. Otherwise it copies a 40-byte record to the stack and draws a bordered panel once. It then polls
two controllers through 0x30-byte records (status byte at +1, pressed halfword at +2), and draws ten rows of a page
table (`T[page][j]`, 16-byte entries, 10 to a page) with `y = j * 10 + 0x3C`. The saved best was an m2c draft at 6787.

The source change, and the measured result before and after (scores, the judge used):

All scores are from `fast_judge.py` (the app's judge-worker) and were confirmed in the app.
- Typed rewrite from the target: `Rec40 sp20; sp20 = D;` for m2c's 16-byte word loop and tail; `extern MenuEntry T[][10]`;
  the extra call arguments m2c guessed were dropped (`signatures.py`). The panel's alpha becomes
  `if (G == 0) { f(1); g(0); } draw(.., (G == 0) ? 0x60 : 0xB0, ..);`, not m2c's
  `v = 0xB0; if (G == 0) { f(1); g(0); v = 0xB0; if (G == 0) { v = 0x60; } }`. cse with `-fthread-jumps` knows `G` is
  still in `$v0` on the path that skipped the calls, so it sends the first `bnez` past the second test, with `li $v0, 0xB0`
  in its slot. m2c's local keeps 0xB0 in a saved register (`beql`). 6787 -> 2375.
- The pad loop as a do/while with a byte offset (`D_status[off]`, `*(u16 *) &D_pressed[off]`) and `v[sel[j] + 1]` for
  the row's option: 1355.
- `i = 0` once after the panel block, not in both paths: 1210. With the row read as `(T[page] + j)->v[..]`: 475.
- The else arm's `off += 0x30` after its inner `if` (the library's `update_after_guard_all` site; its other site, which
  moves the panel flag's clear below `freeActor`, is worse): 75. Before this, reorg stole the counter's step into a `bnel`.
- The third table read through a row local, `row = T[page]; row[j].v[sel[j] + 1]`: 60. Written out, GCC adds the
  table's symbol last and folds `+4` into the hoisted address (`%lo(T+4)`). Through the row it adds the row to the table
  first and keeps `lw $a2, 4($v1)`. A block-scoped `__typeof__(&T[page][0]) _row` gives the same 60.
- The offset as `off = i * 0x30;` at the top of the body, with its start and both steps dropped: **0**. loop.c reduces
  the product, so its zero comes after the hoisted loop constants (`li $s4, 5; li $s3, 4; la $s2, ..; move $s0, $zero`).
  An offset of its own is zeroed before them.

decomp-repair #4678 (`do_while_stepped_offset_product`'s new site and `table_row_block_local`) takes the 475 source to 0
by itself (475 -> 15 -> 0). #4681 (`retested_value_ternary_argument`) takes the m2c alpha form to 0 (750 -> 0).

Failed experiments that would otherwise be repeated:

- The offset as `[i * 0x30]` subscripts (2405, or 2021 with a step in each arm): loop.c reduces the address givs to
  pointers, but the target keeps `lui; addu $v0, $v0, $s0; lbu %lo(..)`.
- A pad record (`((Pad *)(D - 1))[i].status`): 1985.
- `continue`, a `goto`, or a counter step in each arm, in place of the offset's position: all 475, the same instructions.
- The row read as `(j + T[page])->`, `(&T[page][0] + j)->`, `(*(T + page) + j)->` or a `MenuEntry *` cast: all 75. A
  pointer to the element (`e = &T[page][j]; e->v[..]`) or to `v`: 1253.
- `off = 0; i = 0;` in that order: 225.

What is controlled evidence and what is one function:

One function. Each step was judged alone and in combination, and the final source is verified exact in the app. The
compiler explanations (cse jump threading, loop.c's giv start after the moved invariants, reorg's branch prediction)
come from reading GCC 2.7.2's `reorg.c` and from the dumps, not from a controlled test.
