---
title: A display-list command whose color a test picks is written once in each arm, not after a selecting local (SN GCC 2.7.2)
kind: function
compiler: SN GCC 2.7.2 (sn-n64-272-0006) -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

An N64 draw helper of 201 instructions (translate, scale and load a matrix, then a few display-list commands through
a global `Gfx` cursor), `sn-n64-272-0006 -G0 -mips3 -O2 -mgas -meb -mhard-float`. Its twin, a matched neighbour one
function earlier, gave everything but one switch arm. In that arm the target picks a primitive color from a frame
counter's low bit (`beqz; lui $a1,0x80` / `lui $a1,0xff`, then one `ori $a1,$a1,0xff`), writes the command, then
the next command reloads the cursor with a fresh `lui %hi(cursor)` of its own.

The source change, and the measured result before and after (scores, the judge used):

`c = 0x800000; if (frame & 1) { c = 0xFF0000; } { Gfx *g = cur++; g->w0 = 0xFA000000; g->w1 = c | 0xFF; }`
(1775, fast_judge) becomes the command written in each arm with its own constant,
`if (frame & 1) { {cmd 0xFF00FF} } else { {cmd 0x8000FF} }` (0). Keeping the local and setting it in each arm
before the command is exact too. cse works on each arm, and jump2's cross-jumping merges the identical tails
afterwards, so the next command starts after a label: it reloads the cursor and rebuilds `%hi`, where one
straight-line block shared both and hoisted the next command's constants above this one's stores.

Also needed, each already a library family: the switch in the order the compare tree jumps to (2, 1, default:
`compare_tree_default_switch`), `case 0:` beside `default:` (`default_neighbour_case`; without it 270) and the
switch on the value as unsigned (`unsigned_switch`; signed 730). `override_store_split` does the arm split but
takes only a single statement as the use, not a braced command block: repair request 1797887229-fce3.

Failed experiments that would otherwise be repeated:

- Writing the command through a `u32 *` (`g[0] = ..; g[1] = ..`) to stop the in-struct store from passing the
  cursor's reload: 970. `g[1]` is still `mem/s` (pointer plus constant), so it slides past the reload; `*g++ = ..;
  *g = ..;` gets 665 and the arm split with `*g++` 30. The struct form with the split is exact.
- Copying the next command into both arms as well: 1550.

What is controlled evidence and what is one function:

One function, matched in the app (score 0 recorded under its per-function profile). The cross-jumping reading
is from the dumps' order (cse before jump2), a hypothesis not traced in the compiler source.
