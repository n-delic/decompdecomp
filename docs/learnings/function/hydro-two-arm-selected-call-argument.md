---
title: A conditionally picked first argument is a call written in each arm (KMC GCC 2.7.2 -g)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-23
---

An 82-instruction N64 spawner looks up a cell, takes a node from a pool and fills a record. The target sets
`move $a0, $zero` in the branch's slot, loads the hint in the taken path, then moves the two float arguments into
`$a1`/`$a2` in **both** paths, joined by a `j` to one `jal`.

The source change, and the measured result (the app's judge): a local set to 0 and overwritten under an `if`, then
passed once, or a `?:` argument, scores 600 under `-g` (six rows missing: the duplicated argument moves and the
`j`). The call written in each arm is exact (0):

    if (count != 0) { cell = find(first->hint, x, z); } else { cell = find(0, x, z); }

`prove_chain.py --families all` reaches it from the machine draft in one step (`selected_argument_call_split`), but
only when the chain runs under `-g`: under the project's default flags the draft scores 1430.

What is controlled evidence and what is one function: one function, both spellings judged under the same flags.
