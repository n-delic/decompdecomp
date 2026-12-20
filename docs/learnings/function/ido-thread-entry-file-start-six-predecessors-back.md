---
title: An IDO thread entry placed by six matched predecessors, back to its file's 32-aligned start
kind: function
compiler: ido-5.3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: controlled
date: 2026-12-20
---

What the function (or case) looked like and the exact compiler and flags:

A 45-instruction N64 thread entry of a puzzle game (`ido-5.3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul`):
`osSetEventMesg`, then `while (1)` receiving a message and either calling a hook and parking at low priority or
starting the fault thread. m2c's draft was right in every instruction but one nop before the dead epilogue after the
infinite loop (100): IDO pads that epilogue to a 32-byte boundary of the object's `.text`
(ido-infinite-loop-epilogue-alignment.md). The function starts at 28 mod 32; its three nearest predecessors (two
debug-print helpers and the 2,688-byte fault thread) all start at 16 mod 32, so one to three of them in front always
put the epilogue 16 bytes off (400). The nearest matched predecessor at 0 mod 32 is six functions back, and all six
are matched and contiguous.

The source change, and the measured result before and after (scores, the judge used):

No change to the function's C. The unit of the six predecessors' matched C and m2c's draft judged 0
(`fast_judge.py`, app's judge, `predecessor_context.verified`, every predecessor relinked exact), once three things in
the app were fixed:
- `predecessor_context.MAX_FUNCTIONS` was 4 (three predecessors): raised to 8. Every auxiliary entry is still linked
  and must be exact, so the cap only bounds the work.
- The lane's `dead_epilogue` test refused this target: its slot is followed by the very padding nop the match needs
  (`b; nop; nop; lw; addiu; jr; nop`). It now skips padding nops.
- Joining the files: the fault thread's matched C already holds its own three predecessors (it matched that way), so
  that source replaces theirs (`_sources`); a prototype in it that disagreed with a later file's definition
  (`void f(u32, char *, void *);` vs `void f(s32 arg0, s32 arg1, u8 *arg2) {`) takes the definition's header; and three
  data symbols declared with two types (`char D[]` / `M2C_UNK D` / `s32 D`, `u16 *D` / `s32 D`, `s32 D` / `u32 D`) are
  declared once, as the first scalar declaration, with each other file's uses cast to its own type
  (`((u16 *) D)`, `((char (*)) &D)`, `((char (*)[]) &D)`).

Failed experiments that would otherwise be repeated:

A macro of the file's own type, `#define D (*(s32 (*))&D)`, compiles, but IDO builds that address in a register
(`lui; addiu; lw 0(..)` where the plain symbol is `lui; lw %lo(D)`): a matched predecessor grew 16 bytes and the
entry moved again (400). Compiling the unit with `-mips2` changed every predecessor's size (the whole range is
`-mips1`).

What is controlled evidence and what is one function:

The alignment rule is controlled (earlier finding). That casts of a value or an address keep IDO's codegen while
`*(T *)&sym` does not is measured on this unit (function sizes in the object, and the judge). The six-back file start
is one function. The Deep Permuter's `predecessor_units` lane now offers the units that start at 0 mod 32 first, up to
seven predecessors, then the nearest one to three.
