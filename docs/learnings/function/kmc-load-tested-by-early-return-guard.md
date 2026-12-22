---
title: A global loaded into a local and tested by an early return is the global tested first (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

A 140-instruction N64 function (KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2`) takes a node from a free list; when
the free list is empty it walks the active list for the node farthest from a camera position (a three-float distance
loop), recycles it and takes the freed node, then fills a four-byte colour record (bitfields, one of three values per
channel by a mode parameter) and passes it to an allocator, returning NULL and recycling the node when that fails.

The saved best (1385, an m2c draft with gotos, `M2C_FIELD` and the colour word built with masks) was replaced by plain
C written from the target: a `Node` record, a `for` loop over the three coordinates, a bitfield `Color` for the masked
word, conditional expressions for the channels. That scored 895 in the standalone judge. Two edits then matched it:

| edit | alone | together |
|---|---|---|
| the allocator's failure arm as the early return: `if (p == NULL) { recycle(n); return NULL; } ... return n;` | 315 | |
| `n = G; if (n == NULL) { return NULL; }` written as `if (G == NULL) { return NULL; } n = G;` | 890 | 0 |

The second is the one the target's opening shows: `lw $v0, G; beql $v0, $zero, exit; move $v0, $zero; move $s0, $v0`.
With the local tested, cc1 loads the global straight into the local's saved register and branches on it; with the
global tested, it is a value of its own that cse hands to the local afterwards, so the branch reads a scratch register
and the copy follows. The rule `else_load_tested_in_guard` already said this for a load tested in an `else`; its new
third site (decomp-repair #4260) takes the early-return form. `exit_run_outline` finds the first edit.

Failed experiments that would otherwise be repeated: earlier agents' notes tried if/else and early-return spellings of
the guard on the m2c draft (2435-2890) and merging the loop pointer with the result variable (2580); on the plain
rewrite the guard edit alone moves the score only 5, so a one-step search from the plain source sees it only after the
failure arm is moved. From the saved best, the pinned library (0.6.716, every child judged) chains
`exit_run_outline`, `set_once_local_reuse`, `callee_arity_trim` and `last_use_shift_in_place` (1385 -> 295, register
rows only in the colour word's masked inserts); decomp-repair main's `stack_word_byte_inserts_bitfield`, written for a
sibling function of the same game, makes that 0. So the saved-best path needs only the pin; the plain-rewrite path
needed the new guard site.

What is controlled evidence and what is one function: one function, both edits judged by the app's standalone judge and
the match recorded by the app (linked bytes identical). The cse reading of the guard is a hypothesis from the target's
instructions and the rule's earlier case, not read in cse.c.
