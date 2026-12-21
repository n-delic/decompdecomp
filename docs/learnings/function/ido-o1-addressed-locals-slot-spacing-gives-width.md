---
title: IDO -O1, the frame too large and a halfword-spaced spXX local: the slot spacing is the local's type
kind: function
compiler: ido-7.1 -O1 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

A 26-instruction N64 function with no saved registers that only calls four controller-pak library routines, passing
the addresses of its locals (`addiu $a0, $sp, 0x22`, `addiu $a1, $sp, 0x24`, `addiu $a2, $sp, 0x20`; frame 0x28).
Every differing row was a stack offset: the frame was 0x68 against the target's 0x28 and one address 0x28 against 0x22.

m2c names a local by the target's offset, but a local that is only ever passed by address has no load or store to
type it, so m2c declares it as a word (`M2C_UNK sp22; s32 sp24; M2C_UNK sp20;`). Those three cannot all be words:
0x22 is not word aligned, and two bytes lie between 0x20, 0x22 and 0x24.

The source change, and the measured result before and after (scores, the judge used):

```c
s32 sp22[16]; s32 sp24; M2C_UNK sp20;    ->    s32 sp24; s16 sp22; s16 sp20;
f(sp22, &sp24, &sp20);                         f(&sp22, &sp24, &sp20);
```

App judge (`fast_judge.py`, confirmed by a live submission): saved best 6 -> 0, m2c's draft 12 -> 0. The saved best's
`do { } while (0)` fences change nothing either way. IDO accepts an `s16 *` passed to an `M2C_UNK *` parameter.

Failed experiments that would otherwise be repeated:

- The declarations sorted (highest offset first) but all three words: 12.
- The right widths in the draft's order (`s16 sp22; s32 sp24; s16 sp20;`): 12. Only both together are exact.
- `s16 sp22[1]` for `s16 sp22`: 12, since IDO aligns an array to a word.
- A search had sized the frame with `s32 sp22[16]`: 6, a dead end. All 468 children of the installed library's
  families stayed at 6 or worse.
- Earlier attempts under `-O2` (881 and 336) kept `&sp24` in `$s0`; `-O1` rebuilds the address at each call.

What is controlled evidence and what is one function:

One function, with each half of the edit measured alone. The top-down, declaration-order layout is the one
`ido-fault-thread-frame-pads-and-predecessor-context.md` measured with small probes. The halfwords' signedness is not
in the bytes: `u16` would compile the same. decomp-repair `ido_sp_slot_width` emits the widths and the order as one
child when every home then comes out at the offset its name says.
