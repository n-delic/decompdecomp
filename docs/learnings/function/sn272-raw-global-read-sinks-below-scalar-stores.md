---
title: SN GCC 2.7.2: a raw offset read of a global record sinks below the scalar stores after it; a struct member read stays at its address
kind: function
compiler: SN GCC 2.7.2 (sn-n64-272-0006) -G0 -mips3 -O2 -mgas
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags: an N64 menu's enter routine (57 instructions, `sn-n64-272-0006 -G0 -mips3 -O2 -mgas -meb -mhard-float`). It stores the address of a global record, copies one word of that record (`lw $v1, 0x1c($v1)`) to another global, and stores two scalar globals before a call. The target loads the word right after `sw` of the address; ours loaded it after both scalar stores, with the prologue's `sw $ra` moved too.

The source change, and the measured result before and after (the app's judge, isolated; the last one recorded by the app):

| source | 0004 build | 0006 build |
| --- | --- | --- |
| saved best: raw read, `f(&gMode)` | 335 | 520 |
| `f()`: the target's `$a0` is only the `%hi` base of the store to `gMode` | 385 | 430 |
| `((Rec *)gRecord)->f` instead of `*(s32 *)(gRecord + 0x1C)`, argument kept | 335 | 520 |
| both | 795 | 0 |

Why: the first scheduler's order is the same for both spellings and already has the load after the two stores. In the second one (`.sched2`), the raw read goes through an address in a register and is not `MEM_IN_STRUCT_P`, so it depends on the earlier scalar stores and only becomes ready once they are placed (`31` is not ready until `19` is). The member read has no such dependence, so it moves up past them until its address stops it.

Lessons: the wrong build scored better at every step but the last (335 against 520, 385 against 430), so compare the kinds of rows and not the scores: under 0006 no register row was left, only order. With the member read, eight or more orders of the statements were exact, so the order was not the difference.

Failed experiments that would otherwise be repeated: reading the word through the pointer global just stored (`*(s32 *)(gCurrent + 0x1C)`), with or without a local: 430, the same code as the raw read. Every library family from the no-argument source (`prove_chain.py --families all`, 400 variants) stopped at 235.

What is controlled evidence and what is one function: the two spellings were compiled with nothing else changed and their dumps compared; the 0 is one function. decomp-repair: `target_call_arity` makes the argument edit, the rule `global_array_member_read` (#3860) the other.
