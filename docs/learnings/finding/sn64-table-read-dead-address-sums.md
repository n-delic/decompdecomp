---
title: Table reads leave a dead address sum per read while their symbol pseudo stays live
kind: finding
compiler: sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-12
---

What the function (or case) looked like and the exact compiler and flags:

A 1,012-instruction N64 actor update (SN GCC 2.7.2, `-G0 -mips3 -O2`) with a script interpreter, steering and terrain
code, at score 42: every instruction matched except the frame (`0xa8` against the target's `0xb8`, 20 rows of saved
register offsets) and two swapped registers in a byte-reading loop. All real spill slots and locals already sat at
the target's offsets, so the missing 16 bytes are two more unused 8-byte slots after them. Spill slots go in pseudo
order, and an unused one is a pseudo whose only reference is a `(use (reg N))` that combine left (see
`unused-spill-slot-from-folded-loop-entry-compare.md`). The `.flow` dump (`passes.py`) of the candidate had six.

Mapping each `use` back to its set in the `.cse2` dump:

* Four were `(plus (reg idx) (reg sym))` address sums of reads of one sine table, where cse had loaded the table's
  symbol into one pseudo for several reads in an extended basic block. Combine folds the symbol into each `lhu`
  (`%lo(sym)($at)`), but the sum's own set goes and its `use` stays.
* Two reads whose symbol pseudo dies at the second read leave one dead sum (the case-4 pair, the yaw pair).
* Two reads whose symbol pseudo stays live leave two. In this function the steering pair's symbol pseudo is also
  used by a later pair after a call, kept in `$s1` (`lui $s1,%hi(sym); addiu $s1,$s1,%lo(sym)`). That later pair
  reads through `$s1` and leaves none.
* One came from two `*cursor++` byte reads of a random-number pointer (`(temp << 8) + *p++`), and one from the byte
  loop's narrow `s8` local (a `subreg` copy of the `lb`).

So the count of unused slots is a count of combined address sums, not of variables. Two more slots would need two more
reads whose symbol pseudo outlives them. The linked code is already identical, so that would have to come from the
same instructions with a different cse sharing, which no natural rewrite gave.

The source change, and the measured result before and after (scores, the judge used):

No match. Neutral rewrites at 42 (the app's judge) that read as the original: each m2c switch with offset cases
(`(s16)(op + 1) < 0x1A`, `(s16)(op - 1)`, `(s16)(op - 5)`) written as `switch (*(s16 *)p)` with the original case
labels, friction clamps written as `if (v < 0) { v += f; if (v > 0) v = 0; } else if (v > 0) { ... }` (GCC makes
the `-(v < 1) &` masks itself), `x->w &= 0xFFFF` for the target's `lhu 0x42` re-read of a word at 0x40.

Failed experiments that would otherwise be repeated:

* Reading the position and velocity through `s32 *pos = (s32 *)((u8 *)obj + 4)` to make cse miss the stored values
  (the target reloads `0x4`, `0x1c`, `0x24` right after storing them): 42 -> 3172. cse still saw the same addresses,
  and fewer `obj` references swapped two saved registers.
* Dropping any one `volatile` re-read (177 to 1032). Folding the steering yaw arithmetic into one expression (247 to 582).
* `int` or `s16` types for the byte loop's local: the dead `subreg` copy goes and the frame shrinks (247, 732).
* Comparing the byte against -1 through a second memory read: cse merges it (42).

What is controlled evidence and what is one function:

One function, read from its own pass dumps. The rule that unused slots come from combine's `use` of a dead pseudo is
from the earlier finding. The mapping to shared table symbols, and to how long the symbol pseudo lives, is this
function's.
