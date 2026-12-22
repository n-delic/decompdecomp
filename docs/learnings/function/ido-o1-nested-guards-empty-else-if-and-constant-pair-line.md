---
title: IDO -g3 -O1 nested guards as an empty-arm else-if chain, and two constant locals on one line
kind: function
compiler: ido-5.3 -g3 -O1 -mips1
evidence: verified
date: 2026-12-22
---

What the functions looked like and the exact compiler and flags: two functions of an N64 racing game, both under
`ido-5.3 -g3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712` (applied per function through
an exact `compiler_experiments` trial; both sat on the project's `ido-7.1 -O2 -mips2` default, which no source reaches).

1. A HUD loop (189 instructions) over 0x30-byte records `{ s32 flags; TextBlock blk; }` that draws each visible block
   with a shadow copy. The target recomputes the element address (`lbu i; lw base; sll; subu; sll; addu`) before each of
   three tests (`blk.c != 0`, `flags & 4`, `flags & 2`), but reuses the third test's register for the first statement
   of its arm.
2. A sound-slot update loop (178 instructions), sibling of a matched one, whose else arm stores 2 and 1 to two `u32`
   locals: `li $t8, 2; li $t9, 1; sw $t9, 0x20($sp); sw $t8, 0x24($sp)`.

The source change, and the measured result (the app's judge, fast_judge):

1. Nested `if (c != 0) { if (!(flags & 4)) { if (flags & 2) {..} else {..} } }` (or m2c's `if (c != 0 && !(flags & 4))`)
   judged 1755; `if (c == 0) { } else if (flags & 4) { } else if (flags & 2) {..} else {..}` is exact. Each empty arm puts a
   label before the next test, which ends IDO -O1's basic block (ugen keeps register contents only across a fall-through
   into an unlabelled block), so every test reloads `i` and the base. Before that, the loop as `if (recs[0].flags) do {..}
   } while (recs[++i].flags);` (u8 `i`: the `andi` of the incremented value indexes directly) took 2105 -> 1755, and the
   locals declared `i, recs, tmp` (homes from the top of the frame down) 2197 -> 2105. decomp-repair rule
   `ido_nested_guards_empty_else_if` (#4371), the integer-guard version of `ido_float_guard_empty_then`.
2. `sp24 = 2;` and `sp20 = 1;` on two lines: 20 (each `li` stays beside its `sw`; swapping the statements swaps the
   constants' registers, 30). On one line, `sp24 = 2; sp20 = 1;`, exact: as1 under -g3 schedules within a source line, so
   the constants load in order and store second-first. The matched sibling had its arm written on one line too.
   decomp-repair rule `ido_g3_constant_local_pair_line_join` (#4375), the locals' version of
   `record_member_store_line_pairs`.

Also seen in this batch (same profile, same file habits): m2c's byte fan-out through register temporaries (`t = v; D[0x22]
= t; s = t; D[0x21] = s; D[0x20] = s;`) is a chained assignment `D[0x20] = D[0x21] = D[0x22] = v;`, and only with the
temporaries' declarations gone (60 -> 0; kept as `register`: 107, kept without: 25). That needs a rule capability to drop a
now-unused local, so it is on the repair list, not a rule.

Failed experiments that would otherwise be repeated: `!(c == 0 || flags & 4)`, `(flags & 4) == 0` and the bare
`c && ..` spellings of the joined guard (all 2105); ido-5.3 or ido-7.1 without `-g3` (2375, 2480); `-O2` (15000+).

What is controlled evidence and what is one function: each rule was run with the library's built binary on the C before the
change (child judged 0) and on C without the shape (no child). One function each.
