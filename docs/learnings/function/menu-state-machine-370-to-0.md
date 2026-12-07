---
title: menu state machine 370 to 0
kind: function
compiler: SN GCC 2.7.2 (sn-n64-272-0001) -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-07
---

What the function (or case) looked like and the exact compiler and flags:

A 593-instruction N64 menu state machine in an overlay (SN GCC 2.7.2, `-G0 -mips3 -O1 -mgas -meb -mhard-float`, no
profile change): an outer `switch` on a state byte through a 12-entry jump table, a nested switch on the same byte
in the default block (m2c's `block_76:` reload), a pointer to a global history array kept in a saved register, and
runs of stores through `M2C_FIELD(&SYM, ...)`. The saved draft scored 370.

The source change, and the measured result before and after (scores, the judge used):

Measured with fast_judge (the app's judge, with the overlay jump-table fix of #5867):
1. Each switch arm that uses the history pointer sets it again (`state = (u8 *) &gMenuHistory;`) and writes through
   the global itself: 370 -> 50 (family `switch_arm_symbol_base`).
2. The switch's `0x44`/`-0x44` result gets its own local, and the other value of the shared variable (`-0xA0`) has
   both sets and the call at their join in `do { } while (0)` scopes. Each scope adds loop-depth weight, which lifts
   that pseudo past the pointer in global.c's `floor_log2(refs) * refs / live` order: 50 -> 35. The split alone
   gives 105 and the scopes alone 50 (family `switch_result_web_weight`).
3. `D_802288C0_code_80222D60` written as the real symbol `raceEntryOrder[i]`, and case 8's three stores through
   `&menuToggleFlag` taken through a local already passed as a call argument and set in a fence
   (`do { var_a0 = (s32) &menuToggleFlag; } while (0);`) (family `store_run_carrier_fence`).
4. `case 9: case 10:` placed before the `block_76:` label inside the default block, because the target's table
   sends 9 and 10 to the reload, not to `default`: 300 -> 0, byte-identical (family `jump_table_label_cases`).

Failed experiments that would otherwise be repeated:

- The existing families (prove_chain over the library) gave no improving child. Partly that is because the body
  holds `#define` lines, which `view()` declines; the new families use `view_with_defines`.
- `jump_table_missing_cases` cannot help when no labelled case enters the address the table names.
- Before #5867 the judge could not read jump tables stored before the overlay's code in ROM, so no candidate with
  a switch linked byte-identical (a fixed 300); judge such functions with a build that has the fix.

What is controlled evidence and what is one function:

One function. Each step was reproduced by its family's child on the real candidates. The loop-depth weighting of
`do { } while (0)` is consistent with earlier SN GCC findings but is not a controlled experiment here.
