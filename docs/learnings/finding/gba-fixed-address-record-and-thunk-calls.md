---
title: a fixed-address record keeps its offsets in the instructions, and thunk calls are calls through the pointer
kind: finding
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-05
---

What the function (or case) looked like and the exact compiler and flags:

A GBA game, `old_agbcc -mthumb-interwork -O2`. Two shapes that saved bests kept wrong.

1. The target loads a work-RAM address once (`ldr r4, =0x03005240`) and reaches every field as `[r4, #K]`. m2c's field
   spelling on the constant (`*(s32 *)((s8 *)(void *)0x03005240 + 4)`) and the plain `*(s32 *)0x03005244` are both folded
   to one constant address: other pool words, or `adds` from a nearby one. A member of
   `((struct R *)0x03005240)` stays base plus offset.
2. `bl _call_via_rN` is a call through a function pointer held in rN. The decompiler drafts it as a direct call to a
   function named after the thunk's address. The direct call has the same bytes only while the registers happen to agree.

The source change, and the measured result before and after (scores, the app's judge):

- Record members, from the saved best in one step (decomp-repair `fixed_address_record_view`): an 84-instruction fade
  step 1050 -> 0, a 24-instruction script check 1010 -> 0, two 38-instruction record initialisers 1970 -> 0, three
  42-instruction ones 2675, 2735 and 3225 -> 0 (the last two also need the constant stores in the target's order and
  the search's `do { } while (0)` fences opened, which the family's second child does).
- Two 40-instruction siblings: 2325 -> 0 and 1130 -> 0 by hand, which also needed the saved best's source errors
  fixed (a field read where the target stores 0; a function symbol read as a word where the target stores its address).
- A 62-instruction clamp: 975 -> 60 by the family; `(u16)` on the second call's wide-local argument and its fences
  opened -> 30; an `s32` for a clamped `u16` local (`narrow_widening`) -> 0.
- Three records 0x2C bytes apart, set up by two 84-instruction and one 66-instruction functions: 7895, 8015 and 4950 -> 0.
  The target keeps `base + 0x2C` and `base + 0x58` in registers of their own, so the source holds `rec0 = (R *)0x03005240;
  rec1 = rec0 + 1;` pointers, assigned after the earlier statements (assigned at the top they come first: 440), and
  every member through them. `fixed_address_record_view`'s strided child does it from the saved best in one step.
- A function symbol read as a word where the target stores its address (`= sub_X` for `extern s32 sub_X;`): 970 -> 270 with
  `&`, then 0 by existing families.
- A 55-instruction dispatch loop: 425 -> 50 (`fixed_address_indexed_array`) -> 0 with both calls written through the
  tested pointers (`arm_call_veneer_indirect`, which now reads an assigned result and the last test of an `&&`).

Failed experiments that would otherwise be repeated:

- Rewriting every `= sub_X` read of a code symbol declared as data to `&sub_X` across 20 open saved bests made most of
  them worse on its own (their other spellings had adapted to the extra load), though it is the faithful spelling.

What is controlled evidence and what is one function:

Verified by the app's judge on the functions listed, all of one game. The record rule (an offset in the instruction
means a base plus offset in the source) follows from the target; no compiler source was read for it.
