---
title: frame record copy slot and scratch arm
kind: function
compiler: SN GCC 2.8.1 (sn-n64-281) -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: verified
date: 2026-12-14
---

What the function (or case) looked like and the exact compiler and flags:

A 38-instruction N64 method (SN GCC 2.8.1, `-G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64`) with two
arms. One arm stores a pointer into four 8-byte-spaced frame slots, passes the address of a fifth to a call and then
copies two slots into two others that nothing reads (`lw $v0, 0x28($sp)` / `sw $v0, 0x20($sp)`, `lw $v1, 0x18($sp)` /
`sw $v1, 0x10($sp)`, the last in the `j`'s delay slot): iterator copies GCC 2.x keeps because it has no dead-store pass
for memory locals. The other arm calls a virtual method on the same field and touches no slot. The saved draft
(m2c, a `stack_locals` record of `void *spXX; u32 padXX;` fields) lacked the lowest slot (`sp10`) and its copy, so the
frame was 0x40 instead of 0x48, and its other arm wrote the pointer through `frame.sp28`, a store the target never has.

The source change, and the measured result before and after (scores, the judge used):

Both in one step, judged with fast_judge (the app's judge-worker) and confirmed by the app's compile_and_diff:
- add `void *sp10; u32 pad10;` first in the record and `frame.sp10 = frame.sp18;` after `frame.sp20 = frame.sp28;`;
- in the other arm, a fresh local instead of `frame.sp28`.
492 -> 0. The slot and copy alone: 120 (with a hand-kept shared temp, 105, one extra `move`); the arm's local alone: 222.
A separate local for the other arm is required: reusing the first arm's `temp_a0` merged the two webs and added a
`move $a0, $v1` (105). Decomp-repair family `frame_record_copy_slots` gives the 0 child from the saved best.

Failed experiments that would otherwise be repeated:

prove_chain `--families all` from the saved best reached only 471 (call_weight_ladder, store_run_move) before its cap:
no family adds a missing record slot. `frame_slot_copy_records` rebuilds such frames only for straight-line functions
with no saved registers, so it declines this one.

What is controlled evidence and what is one function:

One function; the dead copies being records of which only the first word is used is a hypothesis about the original.
