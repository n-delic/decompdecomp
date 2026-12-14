---
title: Dead frame-slot word copies are 8-byte local records (SN 2.8.1)
kind: function
compiler: sn-n64-281 -G0 -mips3 -O2
evidence: observation
date: 2026-12-14
---

What the function (or case) looked like and the exact compiler and flags:

A 17-instruction function in an N64 bowling game (`func_800224D8`), saved under KMC GCC 2.7.2 but built with SN GCC
2.8.1 `-G0 -mips3 -O2`. Frame 0x48. It stores `$a1` to three frame slots (`0x18`, `0x30`, `0x28`), loads `8($a0)`
into a fourth (`0x38`, in the call's delay slot) whose address is the call's second argument, and after the call
copies `0x28` to `0x20` and `0x18` to `0x10`. Nothing reads the copies. Every slot is 8 bytes from the next and only
its first word is used.

The source change, and the measured result before and after (scores, the judge used):

m2c folded the copies into scalars, merged slots 0x30/0x38 into one `sp30[2]` and dropped the `0x10` copy: 625 under
SN 2.8.1 (417 under the saved KMC profile), and no child of the library's 287 applicable families moved it. Written
from the target as one two-word local per slot, declared in ascending offset order, each used through `[0]`:

```c
s32 sp10[2]; s32 sp18[2]; s32 sp20[2]; s32 sp28[2]; s32 sp30[2]; s32 sp38[2];
sp18[0] = arg1; sp30[0] = arg1; sp28[0] = arg1;
sp38[0] = *(s32 *)((s8 *)arg0 + 8);
func_8001C210(arg1, sp38);
sp20[0] = sp28[0]; sp10[0] = sp18[0];
```

0 under SN 2.8.1 (fast_judge, then the app's `compiler_experiments` trial applied with `suggest`). A struct
`{ s32 a; s32 b; }` per slot with `.a` accesses is also exact. Under KMC 2.7.2 the same source is 60: the `lw $ra`
stays after the two stores instead of between the loads and the stores.

Why (hypothesis from the dumps' shape, not read in the source): an aggregate local stays in memory even without its
address taken, GCC 2.x deletes no dead stores to frame memory, and under `-mips3` an aggregate gets an 8-byte
(`BIGGEST_ALIGNMENT`) slot; locals are laid out in declaration order. Plain `s32` scalars go to registers (copies
vanish), `volatile s32` keeps the stores but gives 4-byte slots (frame 0x30: 12 under SN, 211 under KMC).

decomp-repair `frame_slot_copy_records` re-reads such a straight-line body from the target (slot stores, field loads
off a parameter, slot addresses as arguments, calls with a prototype in the source) and writes it this way.

Failed experiments that would otherwise be repeated:

- 8-byte struct locals copied whole (`b = a`): copies both words, 931 (KMC).
- One-word struct locals (`struct { s32 v; }`): kept in registers, 724 (KMC).
- `volatile s32` locals: right instructions, 4-byte slots, 12 (SN) / 211 (KMC).

What is controlled evidence and what is one function:

One function; the frame and slot rules are consistent with the judge on four variants above, not a controlled study.
