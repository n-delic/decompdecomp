---
title: GBA handle-release loop needs -fno-gcse with the two cse flags
kind: function
compiler: old_agbcc
evidence: observation
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags: a 79-instruction loop over a table of
resource handles (inline handle resolve, one call, else a second call, then set a flag byte and release the slot),
old_agbcc. Exact only with `-mthumb-interwork -O2 -fno-gcse -fno-cse-follow-jumps -fno-cse-skip-blocks`; the other
flag sets tried (the game's `-O2` among them) stayed at 1450 or worse.

The source change, and the measured result before and after (scores, the judge used): from the m2c best (295, the
app's judge), a byte read-modify-write through the u16 pointer written as `*(u8 *)p |= 4` gave 100 (decomp-repair rule
`arm_narrowed_rmw_byte_store`). Under the three flags the rest went 1992 to 0 with: the slot address staged as
offset, base, `base += 0x28`; the resolve helper opened in place with the anchor's address in a local; a second name
for the value in the second branch; and `v = 0;` after the if chain, which keeps the first branch using the first
register (cse makes the longer-lived of two equal registers canonical, `make_regs_eqv` in `cse.c`; that this is why
the later set matters is a hypothesis read from the source and the measurements).

Failed experiments that would otherwise be repeated: goto and inverted-`if` layouts, inline wrappers around either
call, and moving the copy inside `do {} while (0)` left the two registers swapped under the game's `-O2`.

What is controlled evidence and what is one function: all of it is one function. The never-true `& 0x10000` test in
the opened helper is needed (10 without it) and is scaffolding.
