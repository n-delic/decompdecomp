---
title: Equivalent arms preserve an entry pointer copy in SN GCC
kind: function
compiler: sn-n64-272-0001 -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-05
---

A 262-instruction N64 routine starts with an eight-byte aggregate assignment
and a second aggregate assignment. The saved source scored 175 in the linked
byte judge. The target copies its incoming pointer from `a0` to `a2` at entry,
freeing `a0` for use as scratch during the two aggregate copies. The saved
source omitted the entry move and differed in 15 dependent register rows.

The exact candidate put the first existing assignment in both arms of an
`if` on bit 2 of the incoming pointer. Both arms read the same source and
write the same destination. The second aggregate assignment stayed in its
original position after the join. Bit 2 can vary on the relevant
halfword-aligned inputs. The predicate uses the 32-bit pointer representation
of this target and adds no dereference. Each aggregate is still copied once.

The running app's judge verified 175 → 0 on the same profile. The compiler
eliminated the conditional from the linked output and emitted the entry
`a2 <- a0` move with the expected scratch registers. This is consistent with
allocating the scratch registers before merging the identical arms. The
exact bytes establish the outcome for this source, with the specific merge
pass and general applicability still unverified. Inlining, explicit memory
copy, old-style parameter declarations, and typed aliases all tied at 175 in
the prior search.

Keep this scaffold manual. A missing entry move alone provides too little
evidence for an automated pointer test. The archived declarations of two
helpers also differ from their separately verified definitions. At these
sites, the return values are ignored and the one differing integer argument
is either 0 or 1, which reaches the callee in the same O32 argument slot.
Those details explain the observed call bytes. Treat the declaration
mismatches as inherited source defects when reusing this scaffold.
