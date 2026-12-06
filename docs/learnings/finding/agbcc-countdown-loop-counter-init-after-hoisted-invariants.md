---
title: agbcc countdown loop counter init after hoisted invariants
kind: finding
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-04
---

What the function (or case) looked like and the exact compiler and flags:

An 18-instruction leaf of a GBA game (`old_agbcc -mthumb-interwork -O2`) that walks four word slots from `arg0 + 0xC`,
calls a helper for each nonzero slot and clears it. m2c's draft was a countdown: `n = 3; do { if (*p) { f(); *p = 0; }
p++; n -= 1; } while (n >= 0);`. The only rows were the two set-up instructions swapped: the target has `movs r6, #0`
(the zero the body stores, hoisted) before `movs r5, #3` (the counter); the countdown gives the counter first.

The rule (read in agbcc's `gcc_arm/loop.c`): a loop whose counter is used only for counting is reversed by
`check_dbra_loop`, which emits the counter's new start value with `emit_insn_before (gen_move_insn (reg, start_value),
loop_start)`. It runs inside `strength_reduce`, after `move_movables` has already placed the loop's hoisted invariants
before the same `loop_start`, so the reversed counter's start comes after them. A countdown written in C keeps its
start as an ordinary assignment above the loop, before the invariants.

The source change, and the measured result before and after (scores, the judge used):

`for (i = 0; i < 4; i++) { ... }` with the counter only counting (the pointer walk kept): 20 -> 0 (standalone judge,
then the app's compile_and_diff). The counting-up `i = 0; do { ...; i++; } while (i < 4);` is also exact. decomp-repair
`countdown_loop_count_up` offers both children.

Failed experiments that would otherwise be repeated:

The Deep Permuter's dead_loop_length, run_weight_scope, allocation_lever, statement_scope_weight, local_storage and
temporary_hoist trials (85 children), and `prove_chain --combine 8`, never changed the order: no spelling of the
countdown moves its start below the invariants. Indexing the slots (`((s32 *)(arg0 + 0xC))[i]`) instead of walking a
pointer scores 60 (a reordered hoist).

What is controlled evidence and what is one function:

The pass order is read in the compiler source; the score is one function.
