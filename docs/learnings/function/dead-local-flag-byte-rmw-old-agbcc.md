---
title: a dead pointer-sized local carries a flag byte read-modify-write (old_agbcc)
kind: function
compiler: agbcc (old_agbcc) -mthumb-interwork -O2
evidence: verified
date: 2026-12-24
---

A 142-instruction routine that spawns one record per character of a string: it deref's a relocated handle
(`ldrh r0, [r0]` then `adds r0, r0, r1`), loops over a `u8` counter, and in the loop does `ldrb`/`ands` 0xF7, stores
two other bytes, then `orrs` 0x20 and `strb`. Function's own flags, unchanged.

Saved best 3659 (prove_chain `--families all` found nothing), then 0 with the judge. What it took, each measured:

- The last 25 (only `movs r1, #0xf7` / `movs r0, #0x20` swapped): compute the flag byte in the local that held the
  relocation base earlier, already dead by then (`base = p->flags; base &= 0xF7; ...; base |= 0x20; p->flags = base;`).
  A `flags &= / |=` pair, or a fresh local used only there, keeps one block-local quantity that ties with the 0x20
  constant and is allocated first; a variable used in another block is a global pseudo, so the constant takes r0.
- `ldrh r0, [r0]` into the pointer's own register: the offset read as `*(volatile u16 *)obj` (without: 85).
- `tbl[count] = g; count++;` as two statements, not `tbl[count++] = g;` (70).
- `do {} while (0)` levels to lift allocation priorities (loop depth weights the references): two around the first
  call that reads the string parameter (one level: 40, none: 2827), one around the whole loop (none: 2604), one around a
  byte accumulator's `+=` (20).
- The handle deref: `base = (u32)&gRelocBase; base = *(u32 *)base;` before `obj = (u8 *)handle;` (`base = gRelocBase;`
  instead: 1800).

Failed: temporaries declared for the flag byte (`u8`/`s32`/`u32`), inline set/clear helpers, bit-fields (1825), and
loop notes around the flag lines (they stop the zero constant being hoisted: 2740).

Controlled evidence is the removal of each step from the matched source; it is one function, so none is a general rule.
