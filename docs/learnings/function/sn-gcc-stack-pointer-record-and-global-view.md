---
title: SN GCC pointer-slot aggregate and typed global offset views
kind: function
compiler: SN GCC 2.8.1 (sn-n64-281) -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: controlled
date: 2026-12-11
---

An N64 routine unlinked list nodes and passed one pointer slot by address.
The target used eight word stores in slots eight bytes apart and formed
one argument as a stack-pointer-relative address inside that run. The
local aggregate gives each pointer a four-byte gap on this 32-bit
profile. A second source change uses a typed global view when a call
needs the address of the first word and a nearby store names an aligned
field of that object.

The saved candidate scored 3148 under KMC GCC 2.7.2. That source scored
3118 under the SN GCC profile. The following isolated ROM-judge
comparisons hold the SN GCC profile fixed.

| Source change | Score |
| --- | ---: |
| Original separate pointer locals | 3118 |
| Only group the pointer locals and preserve their spacing | 1590 |
| Group the stack slots and stage the guard, link and tail accesses | 110 |
| Remove the aggregate from that 110-point candidate | 1430 |
| Remove the extra copies around the loop's call from the 110-point candidate | 110 |
| Remove the earlier staged link reads from the 110-point candidate | 170 |
| Remove the typed guard from the 110-point candidate | 1010 |
| Remove the staged tail address from the 110-point candidate | 630 |
| Keep the tail global in a typed pointer through its call and store | 0 |

Both global call sites kept their result when explicitly passed a pointer
of the original callee argument type. The generated aggregate, typed
guard and staged link reads each improved the baseline. The generated
aggregate and typed views together scored 60, and composing them with
the link staging scored 0. The generated C used actual first-word members
for both call arguments and kept the original pointee types in both link
loads. The result measures this one
function. The compiler passes accounting for the layout differences
remain unverified.
