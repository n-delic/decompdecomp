---
title: KMC GCC 2.7.2 display list through a scalar global cursor, a volatile index byte and a record-member row read
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 63-instruction N64 display-list routine, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`, saved at 1030. It writes five
commands through a `Gfx *` cursor that lives at a neighbour global plus 4 (no symbol of its own in the project): pipe
sync, set colour image with `osVirtualToPhysical` of a frame buffer, fill colour `(c << 16) | c`, fill rectangle and pipe
sync. The frame buffer is the first word of a 0x98-byte record, indexed by a byte at another global plus 0x204 that the target loads
`lbu`, then sign-extends with `sll 24; sra 24`. The target loads the cursor once before the call and once after it. It never
reloads it between commands, and every cursor store is `lui $at; sw %lo(G + 4)($at)`.

The source change, and the measured result before and after (scores, the judge used):

Exact (app's judge, 1030 -> 0):

    extern Gfx *D_80022DC8;          /* the cursor, at G + 4: a scalar global, typed */
    extern vu8 D_80022D24;           /* the index byte, at H + 0x204: a volatile global of its own */
    extern FrameEntry D_80141FEC[];  /* { u32 framebuffer; u8 pad[0x94]; } */
    g = D_80022DC8++; g->w0 = 0xE7000000; g->w1 = 0;
    g = D_80022DC8++; g->w0 = 0xFF10013F;
    g->w1 = osVirtualToPhysical((void *) D_80141FEC[(s8) D_80022D24].framebuffer);
    ... one `g = D_80022DC8++;` per command

From the saved best, three edits. Each improves alone, in either order (`fast_judge.py`):
- the row read as a record member, `((struct { M2C_UNK f; u8 pad[0x98 - sizeof(M2C_UNK)]; } *) &T)[i].f` for m2c's
  `*((M2C_UNK *)((s8 *)&T + (i * 0x98)))`: 1030 -> 700 (and 520 -> 0 as the last step). The raw read keeps the scalar
  cursor's stores below it; the member read (MEM_IN_STRUCT_P) lets them rise to where the target has them.
  decomp-repair #4243 adds this site to rule `global_array_member_read`.
- the byte as `extern vu8 D_<H+0x204>` read `(s8) D_..`: 1030 -> 630, 700 -> 300.
- the commands written one block each, in order, so each cursor step sits between the packet stores. m2c writes the
  two steps back to back, and flow deletes the first as a dead store: 630 -> 520, 300 -> 0.

Failed experiments that would otherwise be repeated:

- The cursor as a struct member (`gBlock.gfx++`): GCC 2.7.2 reloads it after every packet store (struct vs struct may
  alias), and the base address stays in a saved register: 6828 for the exact source's shape (850 with the named cursor).
- The cursor as a cast scalar at the neighbour's address, `(*(Gfx **)((u8 *)&G + 4))++`: no reloads, but cse keeps the
  CONST address in a saved register for all accesses (one more `$s`, frame 8 bytes larger): 4613 against 850.
  `global_command_run`'s `(*(__repair_cmd **) &CUR)++` on the address-named extern does the same: 4077 where the typed
  `CUR++` gives 1090/520. Only the address-named, typed scalar `D_<addr>` worked.
- The byte non-volatile (`(s8) H[0x204]`, `(s8)(s32)`, shifts by hand, an `s8` member): 850, always `lb`. Volatile but
  off `H + K` (`(vu8 *)`, a `vu8` member): 800, the address built apart (`lui; addiu; lbu 0($v0)`).

What is controlled evidence and what is one function:

One function. The volatile-byte and typed-cursor findings are each checked with several spellings above; the
member-read rule's children were checked from four starting states. Still for builders: repair list 1797924613-c8f8
(`global_command_run`: a cursor at G + K, the typed `CUR++` spelling, a stray statement inside the run) and
1797924614-5004 (the address-named volatile byte).
