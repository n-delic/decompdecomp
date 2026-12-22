---
title: KMC 2.7.2 init routine: m2c's offset loops as for loops over typed records on one counter
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
families: loop_tail_literal_sink, symbol_record_loop, counter_companion, loop_counter_unify, target_call_arity
---

What the function (or case) looked like and the exact compiler and flags:

A 197-instruction N64 initialiser (gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2), saved best 3185 after 27 attempts: five
counted loops over tables of address-named field symbols (strides 0xC, 0x3C, 0x1C, 7), two count-down clears, and calls
between them. The target keeps every loop's counter in `$s1` and one byte offset in `$s0` (`lui $at; addu $at, $at, $s0;
sb $zero, %lo(D_x)($at)` per field). m2c's draft has a counter name per loop, a byte offset stepped beside each, steps where
the scheduler put them (mid-body), the next loop's `off = 0;` inside the previous body (a delay slot), `var_a0 = i << 16;
f(var_a0 >> 16, ..)` for an `s16` parameter and two stray arguments on a `void (void)` callee.

The source change, and the measured result before and after (scores, the judge used):

Written in one go from the target, exact at the first compile (fast_judge, then the app): each set of field symbols as one
record array (`extern Channel D_800EAE00[];`, members at the symbols' offsets), every loop `for (i = 0; i < N; i++)` on one
`s32 i` with members subscripted `D[i].m` (`memset(D[i].data, 0, 0x20)` gives the target's stepped `$s3` pointer by
itself), count-downs `for (i = 0x29; i >= 0; i--) D_end[i - 0x29] = 0;` (the symbol is the array's last element, which the
target's `lui/addiu` names), a byte table read `D_8014FD79[i][0]` from `u8 [][7]`, `void f(s16, u8, s16)` for the call, and
the record list `for (..) { r[i].next = &r[i + 1]; r[i].x8 = -1; } r[i].next = NULL; r[i].x8 = -1;`. 3185 -> 0.

Step by step from the saved best (each judged): one stray argument dropped 2885; prototypes and the pool loop's two stores
in target order 2725; all counters one name 2205; every loop's steps at the end of its body 1325; from there the library
chain (loop_tail_update_order, symbol_record_loop, counter_companion, counter_companion + loop_step_slide,
chained_zero_prefix_stride_index + counter_slot_pointer) reaches 0. The `off = 0;` left in a body moved after the loop:
3185 -> 3110 alone (decomp-repair rule `loop_tail_literal_sink`, #4409).

Failed experiments that would otherwise be repeated:

Greedy library chains from the saved best stall: all families with the 400 cap 1575; thirty loop/counter/order families
uncapped with `--combine 8` 685; from the rule's child 505; with the arity and `s16` edits too 225. They convert loops one at
a time, each keeping its own counter, and merging the counters afterwards is worse (505 -> 610, 1760). Unify the counter
first. `counted_loop_shapes`, `counter_derived_offset`, `indexed_symbol_records`, `record_init_shapes` give no child on
m2c's draft here. Repair request 1797951047-0d92 asks for the whole-function child.

What is controlled evidence and what is one function:

One function. The first-compile match of the typed rewrite is the strong part: for an init routine of this shape, write the
records and one counter from the target before tuning m2c's draft.
