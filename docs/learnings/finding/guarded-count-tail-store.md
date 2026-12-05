---
title: Reuse a guarded loop count for the measured tail store
kind: finding
compiler: SN GCC 2.7.2 sn-n64-272-0001 -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: controlled
date: 2026-12-05
---

A 61-instruction N64 display-list builder read a global unsigned byte into an integer
count. The target tested that register against zero and copied the bound in the branch
delay slot. After the loop, it built and stored a literal command word in the original
count register.

The saved source initialized the count in a declaration, set the index to zero, guarded
on `index < count`, and copied the loop limit inside the guard. It scored 60. The
combined candidate initializes the index first, loads the count and copies the limit
before the zero test, and assigns the measured later command word to the now-dead
count before storing it. The Rust family's generated child scored 0 under the isolated
linked judge. The running app recorded the manual match with the same profile.

Moving the copy before the guard without reusing the count scored 145. Reusing the
count alone scored 60. Moving the copy and reusing the count at the earlier command
store scored 240. No scaffolding was added.

The controlled replay establishes the change for one function. It does not identify
which compiler pass chose the register allocation.
