---
title: A move between a global's lui and lw is a u16 argument widened for a volatile store
kind: function
compiler: sn-n64-272-0004 -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-21
---

A 23-instruction N64 event-mask setter (range check, `lhu` of a table's halfword, exchange with a global word, return
`new & ~old`) was stuck at 15 for 57 attempts. The target copies the new value with `move $a0, $a1` between the
global's `lui $v1` and its `lw`, stores `$a0`, and uses `$a1` afterwards. The saved best put the global's address in a
`do { } while (0)` fence, which made a `move` of the address instead (3 register rows).

What matched (15 -> 0, isolated judge and the app), the rest of the saved best unchanged:

```c
{ volatile s32 *p; u16 narrow; s32 wide;
  p = &gMask; narrow = v; wide = narrow;      /* v = *(u16 *)(table + i * 6), read again after the store */
  old = *p; *p = wide; }
return v & ~old;
```

This is what an inlined `static __inline__ s32 swap(volatile s32 *reg, u16 mask)` expands to; that spelling scores 0
too, when the function widens `mask` into a local before it reads `*reg`.

The rule, read in the compiler's `-da` dumps of the matching source:
- cse replaces a same-mode copy by its source, so `m = v;` disappears however it is spelled (a cast, a helper, the
  reused parameter). `(zero_extend:SI (reg:HI))` is not a copy to cse and stays.
- combine knows the high bits are zero and rewrites it as a plain `reg = reg` move. It would then substitute the move
  into the store, but in GCC 2.7.2's source combine runs with `volatile_ok` 0 (`init_recog_no_volatile`), so an insn
  with a volatile memory operand is never recognised and the register stays.
- the pointer local puts the address's `lui` before the copy.

Scores from the plain form (105, no fence), each part left out in turn: no `volatile` 105, `volatile` on the extern but
not on the pointer 105, no narrow copy 105, by name instead of through the pointer 60, storing the `u16` with no wide
local 215. A `volatile` cast on the pointer is enough; the extern can stay as it is. The wrong narrow types score
worse (`u8` 200, `s16` 410). The zero the target stores through (`sw $v0, 0($a1)`) needs the new value's own variable to
hold 0 before the range check: with another variable for it, 325.

Failed: the sibling builds (`sn-n64-272-0001`, `-0006`, `sn-n64-281`) and `-O2`, `-g`, `-fforce-mem`, `-fforce-addr`
over the non-volatile spellings, none under 15; every library family from the saved best and from the plain form, with
and without the global declared `volatile` (no child improved).

decomp-repair `volatile_exchange_narrow_copy` offers the whole block as one child.
