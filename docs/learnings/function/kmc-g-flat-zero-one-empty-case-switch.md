---
title: KMC GCC -g: a 0/1 if chain that is a switch with an empty case 2
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-23
---

A 188-instruction N64 draw routine. The target's dispatch was `beq v, 1; slti v, 2; beqz end; bnez v, end`, with the
case 0 arm falling through from it. Its matched neighbours use `-g`; this function had no profile of its own yet.

The source change, measured with the app's judge under that profile: `if (s == 0) {..} else if (s == 1) {..}` became
`switch (s) { case 0: ..; case 1: ..; case 2: break; }`, the inner `u8` if ladder became a `switch` (cases 0 to 3), and
an early `s0 = base + 0xAC;` local was dropped: 3115 -> 0. The switch without `case 2` scores 660.

Library chain from the saved best: `zero_one_empty_top_case_switch` (flat-chain site, decomp-repair #5187) 2435,
`embedded_if_tree_switch` 30, `reused_temp_split` 0.

One function; the dispatch shape was already known from the m2c nested form.
