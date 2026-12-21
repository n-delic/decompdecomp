---
title: An element's member stored through a pointer local puts the base first, and shared stack arguments before a test are one call with a ?: argument (SN GCC 2.7.2)
kind: function
compiler: SN GCC 2.7.2 (sn-n64-272-0006) -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

An N64 menu-list update (366 instructions): input moves a cursor over 0x30-byte list items, a fade
counter steps, a rotation is copied to the newly selected item, the item is drawn with a matrix, and
two arrow sprites are queued with a pulsing alpha. Saved under SN GCC 2.7.2 build 0004 at 10348 (a
wrong program: the 12-argument sprite call had 6 arguments). Exact under build 0006,
`-G0 -mips3 -O2 -mgas -meb -mhard-float`, applied as a per-function profile from an exact trial.

The source change, and the measured result before and after (scores, the judge used):

- A plain rewrite from the target (typed item record, the callee's matched 12-argument prototype,
  an `if` chain of five `kind ==` tests instead of a `switch`, which became a jump table) judged
  2950 under 0006 (7625 under 0004).
- The two sprite calls: the target stores every shared stack argument before the test and only the
  differing one in each arm, then one `jal`. That is one call with a conditional argument whose arms
  assign the local: `queueSpriteDraw(..., gFadeAlpha >= level ? (level = 0) : (level -= gFadeAlpha), 0);`.
  Written as two calls in an `if`/`else`: 7466; as the `?:` argument: 5. The polarity of the `?:`
  follows the branch (`bnez` on `slt` to the subtraction arm): `>=` first.
- The last row, `addu $v0, $a0, $v0` (base first) where ours had `addu $v0, $v0, $a0`, in
  `list->items[i].rot = item->rot;` (an aggregate copied with `lw`/`sw`): GCC 2.7.2 expands an element
  used as an lvalue as a memory address (EXPAND_SUM, the scaled index first); the address taken as a
  value puts the base first (RTL: `plus (reg off) (reg items)` versus `plus (reg items) (reg off)`).
  `{ MenuItem *dst = &list->items[i]; dst->rot = item->rot; }`: 5 -> 0. Decomp-repair rule
  `element_member_store_pointer` (#3959) offers it.
- `(u8)(u32)(cosf(x) * 64.0f) + 180` gives the target's unsigned float conversion (the 2^31 test)
  followed by `andi 0xFF`; a float converted straight to `u8` is a signed conversion.

Failed experiments that would otherwise be repeated:

`(list->items + i)->rot`, `i[list->items].rot`, a block-local `items` with `items[i].rot`,
`(*(list->items + i)).rot`: all 5 (each is still an lvalue element). Under build 0004 the same exact
source scores 7625.

What is controlled evidence and what is one function:

The operand order is controlled (only the copy's spelling changed, and the RTL dumps show why). The
conditional argument is one function, two sites.
