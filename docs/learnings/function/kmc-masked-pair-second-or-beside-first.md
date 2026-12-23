---
title: A masked byte pair's second OR stays beside the first (KMC GCC 2.7.2 -g)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-23
---

What the function looked like: a 130-instruction N64 minimap plotter that clears two neighbouring bytes of a buffer
by mask and ORs new bits into them, then does the same one row down. Saved best 1345, 1085 under `-g`.

The source change, judged by the app's judge: the draft had `p[1] = p[1] | c;` after the other row's two mask
statements. Moved up beside `p[0] = p[0] | b;` it gave 1085 -> 100 (register choice and store order). Writing
`x = ...` before `y = ...` then removed one extra `nop` before `mul.s`: 0.

Failed experiments: line breaks inside the two conversion statements (128 layouts) all stayed at 100.

What is controlled evidence and what is one function: one function. decomp-repair rule
`masked_pair_second_or_beside_first` makes the move; `repeated_block_order_swap_one` already finds the swap.
