---
title: script interpreter address named globals and operand load order
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-07
---

What the function (or case) looked like and the exact compiler and flags:

An N64 menu script interpreter in a raw cartridge bank loaded into a shared RAM slot (310 instructions,
`gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g`): a `do { ... switch (*pc++) { 7 cases } } while (delay == 0 && !done)`
loop over a script cursor kept in a global, a sprite-id counter global, a delay global, then a wait-for-button loop.
The cursor (0x800BEC14) and the counter (0x8011B8D8) sit 4 bytes into symbols the split named for something else
(`gCachedResourceList+0x4`, `__osBaseCounter+0x4`).

The source change, and the measured result before and after (scores, the judge used):

1. m2c's draft (`((Rec *)gCachedResourceList)->m4`, pointer arithmetic in the wrong units): 9668. A hand rewrite with
   the cursor as a struct member or `*(s32 **)(sym + 4)`: 14124. Every such access is `(mem (const (plus sym 4)))`
   and loop.c hoisted the address into `$s1`/`$s2`; the target loads `lui; lw %lo(sym+4)` every time.
2. The same rewrite with address-named scalars (`extern s32 *D_800BEC14; extern u16 D_8011B8D8;`, which the app
   resolves by address): 4096. Address-named externs, not `sym + offset`, are the plain globals the original had.
3. Two `case`s that share a tail written as `pc += pc[slot] + 5; break;` / `pc += pc[0] + 1; break;` (cross-jumping
   merges the stores): 3251. The record table as `extern u8 D_8005B8F0[]` read `*(s32 *)(D_8005B8F0 + k * 0x18)`
   (the target keeps its base in `$s2`; a record-array type does not), and the button wait as
   `while (i < 400 && (((btn >> 10) & 1) & (i > 10)) == 0)`: 2215. One block-scoped pointer per arm: 2215.
4. `q = cursor + 4; cursor = q + 1; state = *q;` (the read after the store, through the advanced pointer): 675.
   `id = counter; v = table[k]; counter = id + 1; delay = v;` in the arm whose table read sits between the counter's
   load and store: 205.
5. The last arm `delay = table[k] + *q;` loaded the table first; the target loads `*q` first. Reading `*q` into a
   local in the statement before (`n = *q; delay = table[k] + n;`): 1, the jump table's data, which the judge could
   not read. decomp-repair `binary_operand_load_first` proposes this step.
6. The 1: the bank's .rodata is the raw `bin` after it, at addresses every other bank of the slot shares, so
   `split.trailing_data` refused it. `split.slot_data` maps it for the bank's own functions only: 0.

Failed experiments that would otherwise be repeated:

- `__asm__("sym+4")` names for the globals: refused by the judge (inline assembly).
- `*q + table[k]` (operand order swapped): 650-1120, the add's registers and the arms' shared tail move.
- `kind` as `u32`/`u8`/`s16`, the table read as `((s32 *)T)[k * 6]` or `*(s32 *)(k * 0x18 + T)`: identical code.

What is controlled evidence and what is one function:

One function; every score is the app's judge-worker. The scheduler explanation (equal-priority ready loads keep RTL
order; `a + b` expands `a` first) is a hypothesis consistent with the `.sched` dump, not read from sched.c.
