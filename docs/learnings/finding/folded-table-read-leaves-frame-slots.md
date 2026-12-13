---
title: A table read combine folds to zero keeps the symbol live and adds frame slots
kind: finding
compiler: sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: controlled
date: 2026-12-13
---

What the function (or case) looked like and the exact compiler and flags:

An N64 actor script and motion routine of 1012 instructions (SN GCC 2.7.2, `-G0 -mips3 -O2 -mgas -meb
-mhard-float`), saved at score 22 after 267 attempts. The body matched byte for byte. Only the frame differed:
`addiu $sp, $sp, -0xa8` against the target's `-0xb8`, and every saved register's slot 0x10 lower (22 rows).
`.frame` said `vars=104` against the target's 120: the target has two more unused 8-byte slots after the real
spill slots (sp+0x28..0x4c here), so nothing that allocates at expand time (an unused array, an address-taken
local) can supply them: those land before the spill slots and move every spill offset.

Where unused slots after the spills come from (combine.c, reload1.c): reload's first `alter_reg` pass gives a slot
to every pseudo with `reg_n_refs > 0` and no hard register, in register-number order. Combine leaves such pseudos
when it keeps a `newi2pat`: the death note of the eliminated address register has no insn left to sit on, so
`distribute_notes` turns it into a `(use (reg))` at the block's label. A table lookup is a three-insn combine
(symbol set, address add, load); when the symbol's pseudo is still used after the lookup, combine must keep its set
(as `newi2pat`) and the address register becomes such an orphan. So the first of two lookups in a block leaves a
slot and the last does not, unless something later still reads the symbol.

The source change, and the measured result before and after (scores, the judge used):

```c
temp_a1_4 = (s16)((u16 *)sinTable)[(0x1000 - yaw) & 0xFFF] >> 2;
/* -> */
temp_a1_4 = ((s16)((u16 *)sinTable)[(0x1000 - yaw) & 0xFFF] >> 2) + (((u16 *)sinTable)[0] & 0x10000);
```

The extra read is `zero_extend(mem:HI) & 0x10000`: cse keeps it, combine folds it to 0 through `nonzero_bits` and
deletes the read and its address, so no instruction is added. Until combine gets there the symbol pseudo is live
past the statement's real lookup, so that lookup leaves an orphan too. Here it gave exactly two slots: 22 -> 0
(`setup.py try`, linked bytes identical), frame 0xb8. In toys `x = T[a]; y = T[b];` has 1 orphan (vars=8);
adding `+ ((u16)T[0] & 0x10000)` gives 2 slots more with an identical body, and `+ (((u16 *)T)[a] >> 16)` gives 3.

The same pad at other statements of this function: on the forward rotation lookups and the second lookup after
`vecToAngle` +1 slot (frame 0xb0, body identical); on either case-3 lookup the code changes (7 other rows); two pads
overshoot (0xc0, 0xc8). Pad placement is a search, which is what the decomp-repair family
`folded_lookup_frame_pad` does: one child per assignment that reads a table through a cast.

Failed experiments that would otherwise be repeated:

- The app's score cannot see partial frame progress: 0xa8 and 0xb0 both score 22 (every save row still differs).
  Judge frame candidates by the frame size and the count of non-save rows instead (`fast_judge` rows, skip rows
  where both sides are `sw/lw $sN|$ra, off($sp)` or `addiu $sp`).
- Casts at loads (`(s16)` of a `u16` read, `(s32)(s16)`, `(u8)` of an `s8` read) at all 85 narrow reads: no change.
- Narrow sign-extension re-read forms (`x = o->f; o->f++` leaves an orphan where `o->f = x + 1` does not) exist
  here already (the `0x6C` countdown, the frame counter); other narrow sites had no equivalent spelling.
- The byte-walk loop's `s8` mask spelling gives +1 slot but swaps two argument registers (score 327).
- `volatile_unused_frame_pad`, `address_taken_local` and all 7614 library children: +1 slot at best, never without
  other rows. Unused arrays in any scope: frame 0xb8 but the spill offsets move (24 rows).
- Toolchain probes (`-g`, other SN builds, `-fno-*` flags): frame unchanged or code broken.

What is controlled evidence and what is one function:

Controlled: the toys (same body hash, `vars=` grows by 8 per orphan) and the mechanism read in combine.c and
reload1.c. One function: which statement takes the pad and how many slots it adds depends on the block and on
what else reads the symbol later; KMC GCC 2.7.2 shares the passes but was not measured.
