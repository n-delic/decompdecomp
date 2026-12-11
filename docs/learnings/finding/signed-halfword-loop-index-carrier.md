---
title: Reuse the sign-extended loop index in the sentinel test
kind: finding
compiler: SN64 GCC 2.7.2 (sn-n64-272-0001) -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-11
---

A 216-instruction N64 display-list builder traverses a table of 36-byte
records. The target loads an unsigned halfword link, shifts it left by 16,
then uses the arithmetic right shift for both the sentinel test and the
next record address. At loop entry the target also copies the shifted word
before the first right shift.

A top-tested loop with a typed record lookup and the existing signed
carrier lowered the app's measured score from 1260 to 375. Testing
`(shifted >> 16) != -2` in place of `(s16)index != -2` lowered it to 120.
The carrier is set with `shifted = (s32)((u32)index << 16)` before the loop
and again after fetching the next link. The changed test gives the target's
load, shifts, and branch at the loop backedge. That one source edit is
covered by the Rust `signed_loop_index_guard` repair.

At entry, saving the shifted value in a separate local, copying it to the
loop carrier, then applying `entry >>= 16` for the test scored 110. The
target's entry copy is still missing at 110. The compiler's RTL for the
120 source contains one shifted pseudo shared by the guard and the loop.
An independent `(s16)index` entry test instead gives two shifts in the RTL
dump. That form scores 200, with GCC filling the branch slot with the other
shift.

Reusing `entry` for a zero-valued graphics command word after the loop
preserved the copy and gave a recorded score of 0. The existing store
changes from `word = 0` to `entry = 0; word = entry`. RTL for the 110
source had the copy in expansion. CSE reversed it to make the loop carrier
canonical, and combine removed it. In the GCC 2.7.2 source,
`make_regs_eqv` prefers the new register if it lives beyond the current
block and its last use follows the old register's. Reusing the test local
later appears to prevent that reversal in this SN build. The Rust
`loop_entry_copy_lifetime` repair proposes the guarded loop and the late
assignment together.

Equivalent `while`, guarded `do`, and goto entry tests scored 120 or
200 before the explicit right-shift assignment. Debug, scheduler and CSE
flag probes did not improve 110. Other builds of SN GCC and KMC GCC at
the same optimization level were further from the target.

The scores and the RTL here come from one function. The repair's unit tests
cover the source rewrite and verify that it skips loops that can bypass
the carrier update. Assigning the narrow test's entry temporary to other
post-loop command constants preserved the copy but scored 35–55, with
different register assignments. The exact version relies on using the
same local for the guard and the zero-word store.
