---
title: Move a signed countdown into the for-loop latch in SN GCC
kind: function
compiler: SN GCC 2.8.1 (sn-n64-281) -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: controlled
date: 2026-12-11
---

A 38-instruction N64 initializer filled records in a countdown loop.
Staging two real addresses and the signed sentinel in locals kept the
score at 210. The candidate still decremented the counter before its
remaining pointer advances, followed by a bottom test.

Changing the loop to a pre-tested `for` and moving the decrement to its
iteration expression scored 0. The first test already passes because the
counter starts above the known sentinel, and the body never observes the
counter. The example uses fictional identifiers and a different bound.

```c
for (; remaining != sentinel; --remaining) {
    install(cursor);
    cursor += stride;
}
```

The source comparison holds the staged inputs, compiler and flags fixed.
The compiler pass that accounts for the changed output remains unverified.
