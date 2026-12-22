---
title: KMC GCC 2.7.2 a loop counter's zero in a call's delay slot: its init written after the call statement
kind: function
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags: a 162-instruction N64 menu drawer (a
character grid, 36 cells, nine per row) under the project's KMC GCC 2.7.2 profile, `-G0 -mips3 -mgp32 -mfp32 -O2`. Four
loop variables are set to constants before the first call statement (`s4 = 0xA5; s1 = 0x92; s0 = 0; s2 = 0x6F;`), and the
first call is `applyValueByMode(getCenteredTextX(table[page], 0xA5), 0x6B, table[page]);`. The saved best was at 120,
only order rows: the target has `addiu $a1, $zero, 0xA5; jal getCenteredTextX; addu $s0, $zero, $zero` (the counter's
zero in the delay slot), ours `move $s0, $zero; jal; addiu $a1, $zero, 0xA5` (the argument in the slot).

The cause, read from `passes.py --sched-verbose`: the first scheduler works backwards, and when it reaches the call the
ready inits (31, 34, 37, 40) and the call's argument set (`$a1 = 0xA5`, 54) all have priority 1. Ties go to the higher
LUID, so the argument is placed right before the `jal` and reorg puts it in the slot. A constant init whose pseudo crosses
calls has no dependence on the call (sched.c adds one only for a pseudo that crosses no call), so an init written after
the call statement can still be scheduled above the call, and its larger LUID wins the tie.

The source change, and the measured result before and after (scores, the judge used): `s0 = 0; s2 = 0x6F;` moved
together, in that order, below the first call statement: 120 -> 0 (`fast_judge`, then the app's `compile_and_diff`).
`s2 = 0x6F;` has to come after `s0 = 0;`: it must keep the higher LUID so it is picked first and stays after the call, as
the target has it.

Failed experiments that would otherwise be repeated: every order of the four inits before the call (grid.py, 24 orders):
best 120. `s0 = 0;` sunk alone: 270; `s2 = 0x6F;` sunk alone: 120 (decomp-repair `loop_counter_init_sink` makes these two
children and no combined one; repair list request 1797901616-9e7d). prove_chain `--families all`: nothing in 400 judged
children.

What is controlled evidence and what is one function: one function. The saved best carries five phantom `u8` counters
(set and incremented, never read; flow deletes them) from an earlier search; without them the same edit gives 200 (from
320), so the exact match relies on that scaffolding shifting pseudo numbers. The scheduling rule (priority-1 ties broken
by LUID, an init after a call still free to move above it) is read from the dump, not from a controlled program.
