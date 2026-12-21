---
title: a loop's zero call argument is a local set before an if/else join, which reload rebuilds from the counter's zero (SN GCC 2.7.2)
kind: function
compiler: sn-n64-272-0006 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

An N64 text-list drawer (295 instructions) that walks 0x24-byte records (five language strings, then font, x, y,
colour and flags) and draws each with one of two text routines. One of them takes an `s16` depth that is always 0,
yet the target never stores `$zero` for it: just before the loop, after the hoisted `lui`s, it builds
`addu $v0, $s6, $zero; sll $v0, $v0, 16; sra $fp, $v0, 16`, where `$s6` is the loop counter just set to 0, and
every call stores `$fp`. Saved under `sn-n64-272-0004` (best 9211); it matched only under `sn-n64-272-0006 -O2`, like
its neighbours.

The source change, and the measured result before and after (scores, the judge used):

`s16 z; z = 0;` written as the function's first statement, before the `if (f < 0.0f) ... else ...` that computes a
half-width, and `z` passed to both calls of that routine: 958 -> 0 (all other edits in place; fast_judge under 0006,
then the app's exact `compiler_experiments` trial applied with `suggest`). Written as the literal `0`, or with `z = 0`
after the `if`/`else` (in the same extended block as the loop's preheader), cse folds it and every call stores
`$zero`, the frame is 8 bytes smaller and one more local is spilled.

Why: cse forgets `z = 0` at the `if`/`else` join, so loop.c sees `(s16) z` in the loop as an invariant of a register
and hoists the sign extension to the preheader. `z` is set once to a constant, so it gets `REG_EQUIV` 0 and no hard
register; reload then has to put 0 in a register for the hoisted `sll`, and `find_equiv_reg` reuses the counter's
register, which holds 0 there: hence `move $v0, $s6`. The hoisted value occupies `$fp` for the whole loop.

The other edits, each measured with the rest in place: the records walked by a pointer stepped beside the counter
(`for (i = 0; i < n; i++, it++)`, `it->text[gLanguageIndex]`, `it->font`) instead of `items[i]` (8146 -> 0: the
target keeps two pointers, the record and the record + 0x14, both stepped); `if (flags & 8) x = ...; else x = xoff;`
instead of `x = xoff; if (flags & 8) x = ...;` (300 -> 0: the default-first form let jump2 cross-jump another arm's
`subu` into it); the y and x parameters and their running copies as `s16` (the y parameter `s16` with its running
copy `s16`, no separate truncated copy, fixed the last stack store's source register).

Failed experiments that would otherwise be repeated:

Initialised `z` anywhere after the float `if`/`else`, `z = i`, `for (z = i = 0; ...)` and an `s32 z` all fold to
`$zero`. An uninitialised `s16 z` gets the hoist but reads a garbage register, and is not the program.

What is controlled evidence and what is one function:

One function. The mechanism (cse forgetting a constant at a join, loop hoisting the conversion, reload rebuilding a
`REG_EQUIV` constant from a register already holding it) is general GCC 2.7 behaviour: a `move $vN, $sK` of a
register known to be 0 feeding a hoisted sign extension is the sign of such a local.
