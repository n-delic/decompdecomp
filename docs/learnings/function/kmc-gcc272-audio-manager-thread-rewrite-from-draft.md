---
title: An audio manager thread loop rewritten from the target: indexed stack arrays, volatile queues and pre-loaded call arguments (KMC GCC 2.7.2 -O2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

An N64 function of 511 instructions (KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2`): the SDK demo audio manager's
thread (`__amMain`'s shape: `osScAddClient`, `while (!done) { osRecvMesg(..); switch (msg->type) .. }`, `alClose`) with a
sound-command dispatcher added: it drains a 64-entry ring of `u16` commands, remembers the ids it started in one frame
array and defers repeats into a second, pushes those back, then handles one message of a 16-entry music queue through an
unsigned `switch (word & 0xC0000000)`. Frame 0x178, all of `$s0..$s7` and `$fp` saved; `frameCnt`, `done`, `lastInfo`
and the hoisted `&msg` are spilled (`0x124`, `0x12C`, `0x134`, `0x13C`). m2c's draft was 22034 (frame 0x60: the arrays
were offsets past `s32 sp10`).

The source change, and the measured result before and after (scores, the judge used):

Judged with the app's judge-worker (`fast_judge.py`), each new best confirmed with `compile_and_diff` (recorded 0).

1. Written from the target with the neighbour's types (`AMAudioMgr am` at its own symbol: `D_8015B3B0` is
   `am.audioFrameMsgQ`, and `am.audioInfo[frameCnt % 3]` is addressed off it at `-0x1C0`, as the target does), a `switch`
   for the message (cases 1, 4, 10 give GCC's `beq 4; slti 5` tree) and an unsigned `switch` for the music word:
   22034 -> 7044.
2. The two `u16[64]` arrays declared in the block after the first `&msg` (inside `if (D_80058180 != 0)`): a scalar gets
   its frame slot only when its address is first taken, so `msg` (0x18) lands before arrays declared at the top
   (0x118 otherwise): 7044 -> 6380.
3. The first init loop with a counter of its own, ascending (`for (i = 0; i < 12; i++) slots[i].id = -1;`): loop.c
   eliminates the biv (the target steps only the offset, `addiu $v0, -6; bgez $v0`) only when the counter is dead after
   the loop: 6380 -> 5850.
4. The arrays indexed by their counters (`played[nPlayed++] = v`, `out[nOut++] = v`, `played[k]`, `out[k]`), not stepped
   pointers: the target's `$s5`/`$s1`/`$a0` are strength-reduced givs off one base, `$fp = sp + 0x10`, with displacements
   0x10 and 0x90; and the command an `s32` read from the volatile ring (the target's `andi 0xFFFF`): 5850 -> 3824.
5. The music queue buffer `volatile u32[]` (two full `lw` for `w >> 16` and `(s16) w`, not `lhu`/`lh`): 3824 -> 3380.
6. The two sound calls unprototyped (`playSfxWithPitch();`): the target passes the `u16` reads with no `sll/sra`:
   3380 -> 2034.
7. The trailing arguments read into locals before the call, `pitch = Q[(i + 1) & 0x3F]; vol = Q[(i + 2) & 0x3F];
   f(Q[i] & 0x3FFF, pitch, vol);`: the target loads `$a1`, `$a2` before `$a0`. expand_call evaluates register arguments
   in written order (it pre-evaluates only those containing a call), and volatile loads keep that order: 2034 -> 1619
   (decomp-repair rule `volatile_element_trailing_args_staged`).
8. `pending = 0;` written after the other initialisations: its shorter life raises its priority over `frameCnt`, so it
   takes `$s7` and `frameCnt` is spilled, as in the target: 1619 -> 180 (`loop_counter_init_sink` finds it).
9. The global zeroed just before `osScAddClient` declared `volatile`: its store then fills the call's delay slot after
   the argument moves: 180 -> 0 (`call_slot_extern_volatile_store` finds it).

Failed experiments that would otherwise be repeated:

- Both init loops descending with one shared counter: the first loop keeps its counter (6380). The second loop's
  direction makes no difference (its giv includes the symbol, so its counter stays either way).
- Moving the volatile-candidate store before the second init loop, or passing the queue through a pointer local: 180.
- `declared_as` in a repair rule does not see `volatile` (the qualifier is stripped like a storage word).

What is controlled evidence and what is one function:

One function. Steps 7-9 are library repairs proved on it with `prove_chain.py` (from 2034 without the new rule the
library stops at 415; with it, 2034 -> 1619 -> 180 -> 0). Steps 2-3 follow GCC 2.7.2's own rules (function.c's slot
assignment at the first `&`, loop.c's biv elimination) but were measured on this function only.
