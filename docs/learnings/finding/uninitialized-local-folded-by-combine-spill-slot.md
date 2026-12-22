---
title: An uninitialized local whose only use combine folds still gets an 8-byte spill slot (KMC GCC 2.7.2 -O2)
kind: finding
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

An N64 display-list walker (182 instructions): a do/while over a 12-entry pointer stack with a switch on the command
byte and one call in a case arm. It used every saved register, five hoisted constants caller-saved in t0..t4 around the
call, and a register parameter spilled to its 8-byte reload slot at 0x40..0x47. Profile `-G0 -mips3 -mgp32 -mfp32
-O2`. The code was identical, but our frame was 0x88 against the target's 0x90. The target has an unused 8-byte hole at
0x48..0x4F, then the caller-save area at 0x50. Ours put the caller-save area at 0x48 (score 33).

The source change, and the measured result before and after (scores, the judge used):

```c
    u32 junk;                     /* never assigned */
    ...
            first = (u8) junk >> 8;   /* was: first = 0; */
```

33 -> 0 with the app's judge (byte-identical linked bytes). `(junk & 0xFF) >> 8`, `junk & ~junk`, `(junk & 1) >> 1`
and `(u16) junk >> 16` all scored 0 under fast_judge too.

Why, from the 2.7.2 sources:

- Reload slots (`alter_reg`) are assigned after every expand-time local and before `setup_save_areas`, so the hole
  is a second spilled pseudo: `reg_n_refs > 0`, no hard reg and no REG_EQUIV.
- Tree `fold` and `cse` leave `(zero_extend (subreg:QI junk)) >> 8` alone. `combine` folds it to 0 using
  nonzero_bits, but it runs after `flow`. So flow has already counted junk's refs, and because junk is never set, flow
  also counted it live from entry, round the whole loop and across the call. Combine then deletes the only insn that
  mentions it, and `basic_block_live_at_start` stays stale.
- `global_alloc` still makes an allocno for it (refs != 0). Its priority is about 0, it conflicts with everything,
  and `CALLER_SAVE_PROFITABLE(2, 1)` fails, so it is spilled. `alter_reg` gives it an 8-byte slot (alignment -1), and
  no insn ever reads or writes that slot.

Failed experiments that would otherwise be repeated:

- `char pad[8]` or a larger stack array (`stack[13]`/`[14]`): an expand-time local goes before the reload slot, so it
  moves the spilled parameter to 0x4C (score 2).
- A stale call-crossing pseudo in a low call-used register (a3) does make a save slot without a save. But lone save
  slots are 4-byte SImode and contiguous (`setup_save_areas` loops over registers in the outer loop), so t0 lands at
  0x4C, not 0x50.
- Making the loop flag itself cross the call (`if (f) { f = 0; call(); }`, `f &= ~f`): with 5+ loop-weighted refs
  its priority stays above the last saved-register pseudo, so it takes fp or s7 and another pseudo is spilled.
- Narrow parameter types (a u16/u8 last parameter) give the 0x90 frame, but with `lhu`/`sh` code.
- Copies of a parameter, memory-local structs and SN 2.7.2/2.8.1 profiles: all worse.

What is controlled evidence and what is one function:

Verified on one function, with every alternative compiled and judged. The mechanism has not been tested as a
controlled regression on other functions. Use it when the frame is 8 bytes short, the gap sits after the last reload
slot and before the caller-save stores, and the code is otherwise identical. The repair list has the request to
automate it.
