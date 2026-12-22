---
title: a palette load chosen by a flag is the whole gDPLoadTLUT macro in each arm (SN GCC 2.7.2)
kind: finding
compiler: SN GCC 2.7.2 (sn-n64-272-0006), -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function looked like: a 1,108-instruction N64 tile-map drawer that writes display-list words through a global
`Gfx *` (`_g = (Gfx *)(glistp++); _g->w0 = ...; _g->w1 = ...;`). Its palette load is the six commands of
`gDPLoadTLUT_pal256` or `gDPLoadTLUT_pal16`, which differ only in the count of the `G_LOADTLUT` word (`0x073FC000` or
`0x0703C000`). The target tests the flag (`and`, `beqz`) before the first command, sets the two words that differ in
the arms (`lui $a3, 0x73f` / `lui $a3, 0x703`, the `ori` of `0xF5000100` in both), then one copy of the stores: jump2
cross-jumped the identical rest of the two arms.

The source change, and the measured result (fast_judge, then the app's trial EXACT): `if (flags & 0x1000000) { the six
commands with 255 } else { the same six with 15 }` instead of the five shared commands written once around an
`if`/`else` on the `G_LOADTLUT` word: 8,545 -> 737 alone, then 0 with three edits the library offers or the list now
asks for (`u16` for the cell index, the locals declared in the order of their frame slots, `&table[idx]` as
`(Entry *)(idx * 8 + (s32)table)`).

Also from this function: the texture-rectangle clamp is libultra's `gSPScisTextureRectangle` word for word (`(yl) < 0`
without the `(s16)` the other tests have: the target's `sll $v0, $s4, 2; bgez`), and the 4-bit load's line width is
the macro's `((((lrs) - (uls) + 1) >> 1) + 7) >> 3` (`sra 1`), not `(w >> 1)` of the u8 width (`srl 1`).

Failed experiments that would otherwise be repeated: only the `G_LOADTLUT` word in the `if`/`else` (8,545).

What is controlled evidence and what is one function: one function; repair request on the repair list.
