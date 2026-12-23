---
title: IDO 5.3 - a value live across the whole function burns one ugen temp number per struct copy, but only costs a store; the near-miss that needs it is a C++ method
kind: finding
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: observation
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

A 131-instruction N64 vehicle initialiser (ido-5.3 with the flags above; a C++ virtual method, slot 8 of a vtable) with two
arms that each call two setters with float constants, copy a 7-word table into a frame array (`lw $at` / `lw $tN`
alternating, the 5.3 block-copy idiom) and index the copy by a `u8` global. Every opcode, operand and stack slot of the
saved C (score 165) is the target's; the 33 rows left are only ugen temporary numbers: the target's copy temporary is
`$t3` where ours is `$t2`, and every later temporary of the function is shifted by two (`$t4,$t5,$t6` for `$t2,$t3,$t4`).

What the compiler does (read with `passes.py`, which prints ugen's own assembly):

- ugen hands in-block temporaries out of one pool in the order `$t6 $t7 $t9 $t8 $t0 $t1 .. $t5` and recycles freed ones
  first-in first-out. In every struct copy one pool number is lost with no instruction (the matched twins show the same
  single skip, `la $t8, skip $t9, tmp $t0`); the target loses two.
- A local that is assigned in one arm only and tested after the join with an empty `if (part) {}` makes a value that is live
  through both arms and across their calls; uopt cannot colour it and spills it. That gave exactly the target's second skipped
  number in both arms (every register row matched, 165 -> 100 or 160), but costs the spill's store (`sw $s0, 0x64($sp)`, or
  `sw $zero, ...` for `part = 0;`): an instruction the target does not have, so it is no match and was not submitted.
- The same value defined in both arms, before the `if`, from a parameter's home, from a constant address, from a call result,
  or a bare `if (arg3) {}` anywhere changed nothing (165): copy propagation folds it, or uopt keeps no range.

Failed experiments that would otherwise be repeated (all 165 or worse under ido-5.3):

- Struct copy spelled twelve ways, `Blk7` as `f32[7]`, `s32[8]`, `s16[14]`, `u8[28]`, a union, locals for the source or the
  destination pointer, index through a local, casts on the index (196 spellings), both arrays in one frame struct (755),
  `part`/`slot` locals reassigned per role (every assignment of five call arguments to three locals), parameter copies,
  `register`, empty tests of every local at every statement, ido-5.3 `-O1`/`-O3`/`-g3`/`-mips1`, ido-7.1 and ido-7.1-ncc
  (225), 1,321 library children with `prove_chain --families all` (no child improves), 3,900 random statement insertions.
- Unused declared locals take no frame word (only used ones do), so every probe with an extra used local changed the frame by 8
  and had to give up one of the existing ones.

What is controlled evidence and what is one function: one function. The pool order and the "two skips" reading are read from
two matched twins and the listings, not from the compiler's source. The previous agent's note says the same function is a
C++ method; its real compiler is probably `ido-5.3-cxx` (cfront), which cannot run while the app's Colima volume is full, so the
extra skip is most likely cfront's own temporary and not something C can spell. Retry it there first.
