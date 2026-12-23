---
title: dead switch arm hoists compare constant
kind: finding
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags: a 451-instruction N64 setup function, KMC
GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`. An outer `for (i < 4)` holds an inner `for (j < 4)` whose body picks a
float by `i` (`if (i >= 2) { switch (i) ... } else { switch (i) ... }`) and then dispatches on `i` again. The target
loads every switch-compare constant (1, 2, 3) as `addiu $t0, $zero, K` right before each `beq/bne $s2, $t0`: loop.c
hoisted each constant out of both loops, global alloc left the long-lived pseudo without a register, and reload
rematerialises it in `$t0` at every use. The draft did that for 1 and 2 but loaded 3 into `$v0` locally (6 rows).

The reason, from the loop dump (`passes.py --save`): move_movables moves a movable when
`threshold * savings * lifetime >= insn_count`. Savings counts the matching movables (same constant); lifetime is the
first one's own; threshold is about 1 + the non-fixed registers, minus 3 for each movable already moved. With 137
real insns and 12 movables moved first, constant 3 (two compares, savings 2, life 2) was "not desirable"; 1 and 2 had
three occurrences each. Compares that jump/cse later delete still count, as long as their constant load is still in
the RTL when loop.c runs.

The source change, and the measured result before and after (scores, the judge used; fast_judge and the app agree):
- every switch on `i` written with all four values, empty ones as `case K: break;`: the else-branch switch's compare
  tree (pivot 1, then the `i < 2` flag cse reuses) tests 2 again, and that compare survives to loop.c, so 2 has
  three occurrences: 260 -> 30;
- in the else (`i < 2`) switch, `case 3: break;` written `case 3: continue;`: a dead arm (i < 2 there), but no longer a
  jump to the switch's end, so jump1/cse keep its `(set (reg) (const_int 3))`; 3 gets savings 3 and is hoisted and
  rematerialised like its siblings: 30 -> 0, matched in the app.

Failed experiments that would otherwise be repeated: extra empty cases 4, 5, 100, -1 in either switch (1653 to 4595:
a jump table or another tree); `case 3: scale = scale;`, `case 3: {}`, `default: break;`, `case 3: default:` (all 30:
the compare to the switch's end is deleted before loop.c as before); `case 3: case 2: break;` and a fall-through
`case 2: case 3: ;` (260).

What is controlled evidence and what is one function: one function. The move_movables arithmetic is read from the
dump of that function, not varied on its own. The match also keeps three `do { } while (0)` fences around the
scale call (allocation weight, the library's statement_scope_weight) and a `char pad[0x48]` for the 0xC8 frame.
