---
title: IDO uopt hands out spill slots twice - cross-block spills first (spilltemps), in-block ones after (gettemp) - so an in-block float temp always sits below a cross-block one
kind: finding
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: observation
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

A 94-instruction leaf that builds two 4-bit masks with two float loops (`step = (hi - lo) * 0.25f; pos = -step;
while (pos <= 2.0f * step && i != 4) { ...; pos += step; i++; }`, twice), ido-5.3 with the flags above. The best C
(score 3) has every instruction and register of the target; the 3 rows left are the stack offsets of the two `neg.s`
results that uopt keeps in memory (`swc1 $f10, 0x28($sp)` / `lwc1 $f2, 0x28($sp)` where the target has `0x20`).
The target puts `-step1` at `0x24` and `-step2` at `0x20`; ours always puts `-step1` at `0x24` and `-step2` above it.

The rule (read from the statically recompiled `uopt.c` that the `ido-5.3` toolchain ships, function names intact, and
checked with the `ido-5.3-listing` build's `-Wo,-zdbug:5/6` tables and ~3,000 local compiles):

- uopt allocates every memory temporary from one downward counter below the locals' homes (`gettemp` and
  `spilltemps` both bump the same word and append to one temp list), so a slot's offset is the order it was created.
- **`f_spilltemps` runs first, right after colouring.** It takes the live ranges that cross a block and got no register
  (split remainders, "-ve save" ranges, even stack parameters that are only ever loaded) in live-range order (the
  order the values first appear in the ucode, i.e. in the C) and stack-colours them: each range takes the first temp
  in the list that no interfering range holds, or a new one. So cross-block spills share slots when they don't
  interfere, and their order follows first appearance (`ido-spill-slot-order-follows-first-appearance.md`).
- **`f_gettemp` runs later, during reemission**, for values uncoloured inside one block ("not colored, not
  splittable" in `-zdbug:6`). It reuses a free temp of the same size from the list, else creates one below all the
  others. In this function nothing is free in block 0, so the in-block `-step1` always gets the lowest slot
  (`0x24` in a `0x58` frame), whatever the statement or declaration order.
- `-step2` is live across the first loop (the second loop's entry test reloads it), so it is a split range and gets
  its slot in `spilltemps`: 3 other spilled ranges (most likely the "-ve save" stack parameters, whose slots are never
  written) take the slots at `0x34`, `0x30`, `0x2C` with it, and `-step2` lands at `0x28`, `0x2C` or `0x30` depending only on where it first appears among them. It can
  never land below `-step1`.
- In the target `-step2` is created after `-step1` and a sixth slot is used (frame `0x58` holds 6 temp slots, ours
  uses 5 plus alignment). So the original either made `-step2` an in-block (gettemp) value created after `-step1`, or
  had one more cross-block spilled range or 4-byte local, with `-step1` reusing a freed slot. No C form found so far
  does either without changing the code.

The source change, and the measured result before and after (scores, the judge used):

No match yet (score 3 stays). Measured with local `cc -S` compiles compared to the score-3 assembly:

- every one of the 64 `a <= b` / `b >= a` spellings of the six float compares, x3 spellings of `2 * step`: code
  identical, slots unchanged (0 movement).
- all valid orders of the 8 init statements: 122 keep the code identical, all with `-step1` at `0x24` and `-step2` at
  `0x28` (98) or `0x2C` (24).
- 7 x 7 loop shapes for the two loops (`while`, `if`+`do`, `if`+goto, `for`, `while`+`break`, ...), with and without
  an extra `f32` local: identical code always gives `-step1` below `-step2`; an extra 4-byte local moves both down one
  slot (`0x20`/`0x24`), the wrong way round.
- an empty `if (x) {}` before the loops makes `-step1` cross a block: it then gets a `spilltemps` slot above
  `-step2` (`0x2C` / `0x24`), but the loop's entry test reloads it from memory instead of using `$f0` (score 40+).

Failed experiments that would otherwise be repeated:

Also measured: `-g3` (623), `-mips1` (6871), `-O3` (3), dropping `-Xcpluscomm` or `-Wab,-r4300_mul` (3), ido-7.1 with
the same flags (593). Declaration order only changes the frame (`u16` packing: 0x50 or 0x58).

What is controlled evidence and what is one function:

The allocator order is read from uopt's code (`f_spilltemps` stack-colours spilled ranges against an interference
set and appends new temps with the same counter as `f_gettemp`, which first scans for a free temp of the same size)
and matches every compile measured; one function. Useful probe: `ido-5.3-listing/cc -S ... -Wo,-zdbug:6
-Wo,-l,order.L` names which ranges are "not colored, not splittable" (gettemp, lowest slots) and which are split or
"-ve save" (spilltemps, higher slots).
