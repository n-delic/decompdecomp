---
title: a 1,071-instruction text-strip renderer, 1287 -> 0: linked packed colours are halfwords, and a saved register already in use is taken before a fresh one
kind: function
compiler: SN GCC 2.7.2 (sn-n64-272-0001) -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like: a loop over text boxes that draws two quads and then one 16-row strip per
pass of an inner loop, each vertex coloured from two packed halfwords (`rg`, `ba`) stepped down the strip.

## The last steps (the app's judge)

| Change | Score |
|---|---|
| the third and fourth vertex store `yy + 16`, not a local stepped by 16 | 782 -> 582 |
| the row height read into a local of its own, not into the local that later holds x | part of 375 |
| the four colour initialisers (`r0 << 8`, ...) after the fifth display-list command, not the third | 375 -> 235 |
| `tlut = &font[...]` before the last colour step, so the step's division keeps `$a0` and the command pointer `$v1` | 235 -> 115 |
| the loop's `rg` in a local of its own (it had shared the outer alpha), `a0 = startColor[3];` a plain statement | 115 -> 235 |
| `rg`, `ba`, `rg0`, `ba0` declared `u16` together | 235 -> 0 |

The last two only work together. Narrowing `rg` alone gives 200: the copy `rg0 = rg` then needs an `andi`.
decomp-repair `stored_halfword_group` narrows the linked locals, and its `loop_halfword_web_split` does the split and
the narrowing as one child.

## Why (read in the pinned compiler source, confirmed on the dumps)

- **A saved register that is already in use is taken before a fresh one.** `find_reg` (global.c) makes two passes, and
  pass 0 only considers registers in `regs_used_so_far` (every call-clobbered one counts). So the *order* of
  allocation decides, not only which priority is higher. Here `ba` (18 refs over 366 insns, 1967) has to come before the
  outer alpha (12/184, 1956), and that before `rg` (18/370, 1945): `ba` finds no used saved register free and takes `$t9`,
  the alpha opens `$s4`, `rg` finds `$s4` in use and free. One instruction less in the alpha's life (12/183, 1967)
  puts it first and exchanges `$s4` and `$t9`. Two locals in one register do not have to be one variable: read this
  order before merging them.
- **A halfword local escapes sched1's birth boost.** `birthing_insn_p` launches a register's only set late. The word `rg`
  was set once, so its sum sank below the copy that starts `alpha / 256`; declared `u16` the block comes out in the
  target's order.
- References are counted in flow.c, before combine: a spelling that combine folds to the same code can still rank
  differently.

## Failed experiments

- `do { } while (0)` around the colour sums, the steps or the initialisers: 6,177 to 9,069 from 115.
- `rg += g / 256` in two statements: 115 (block order right, but the extra references give `rg0` `$t8`).
- Reading `startColor[3]` again in the last step, with the alpha copied after it: 285, the right saved registers but one
  `move` left.
- Every one-line move, and a chain of 2,124 library children from 115: nothing.

## What is controlled evidence and what is one function

The two compiler rules are read from the source and agree with every dump taken here; the scores are one function. The
match still has spellings nobody should copy as fact: a `volatile` read and a `volatile` alias of the command cursor in the
setup block, vertex members stored through `*(s16 *)`/`*(u16 *)`, and the icon size held in the local that later holds blue.
