---
title: menu state machine loop hoist budget
kind: function
compiler: sn-n64-272-0001 -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-07
---

What the function (or case) looked like and the exact compiler and flags:

A 771-instruction N64 menu state machine (a `switch` on a state byte, 17 cases, shared `goto` tails that start a
menu animation and play a sound), SN GCC 2.7.2 (`sn-n64-272-0001`) `-G0 -mips3 -O1 -mgas -meb -mhard-float`. One case
loops over controller slots, calls a pad check, and on a hit writes a menu record (`D_800BBE38`) and reads a byte table.

The source change, and the measured result before and after (scores, the judge used):

Isolated `fast_judge` (the app's judge-worker), confirmed in the app. 1205 -> 0, each step a decomp-repair family:

1. `arm_shared_pointer_local` (1205 -> 935): two neighbouring arms reached two globals through m2c's accessor; one
   pointer local assigned at the head of each made it a global pseudo in `$a0` (an argument copy prefers it), so
   jump2 no longer cross-jumped that arm's last `sb` with two `sb ...($v1)` arms.
2. `volatile_cast_unpin` (existing, 935 -> 775): a `volatile` byte store kept reorg from putting it in the `j` slot.
3. `goto_label_call_copy` (775 -> 375): one `goto block_126` arm written with its own copy of the label's call
   (`startMenuAnim(...); goto block_128;`); without it cross-jumping merged that arm's store into another arm.
4. `word_top_byte_read` (375 -> 385 alone): a search's `(u8)(*(u32 *)(&tbl + i) >> 24)` written as `tbl[i]`.
5. `loop_record_pointer_unfold` (-> 115): the record pointer local declared before the loop written as the global's
   accesses in the loop (`(*(Menu *) &G).field` at offset 0, `*(u8 *) inline_fn((char *) &G, 0xCD)` elsewhere) and the
   adjacent `s32 ready = 8;` as the literal. loop.c `move_movables` lowers its threshold by 3 per hoisted register
   (`threshold * savings * lifetime >= insn_count`, threshold 1 + n_non_fixed_regs with a call in the loop): the
   in-loop `&G` and literal 8 use the budget up, so the byte table's address and a constant 16 stay in the loop
   (`lbu %lo(tbl)($at)` and an in-place `li`) as in the target. The accessor matters: cse.c `find_best_addr` folds a
   `plus (reg) (const)` address whose register is known constant into `const (sym + off)` (after a call it did, three
   rows), but never a plain-register address, and the inline function's result is one.
6. `held_copy_do_while_for` (115 -> 0): m2c's `t = G; i = 0; if (i != COND(t)) do { ...; i++; t = G; } while (...)`
   written as `for (i = 0; i != ((u8 *) G)[0x84] - 1; i++)`; the condition's accessor spelling instead scored 1250.

Failed experiments that would otherwise be repeated:

- Making the menu pointer a local assigned inside the loop (at its top, before the hit, at the first store): cse
  folds every offset access after the call (1305-1385).
- Literal 8 alone (685 from the `for` form) or the global-struct accesses alone (1305): only together.
- Moving the `next` pointer's assignment earlier to spend the budget: 1075-1280.
- Earlier agents: -fno-crossjumping, SN 0004/0006 (22720), one-byte structs for the table read.

What is controlled evidence and what is one function:

One function. The loop.c threshold and cse.c `find_best_addr` rules are read from the SN GCC 2.7.2 source in the
toolchains folder and confirmed by the `-dL` dumps (moves logged "not desirable" once the budget ran out).
