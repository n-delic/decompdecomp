---
title: rematerialize command immediates
kind: finding
compiler: SN64 GCC 2.7.2 -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-11
---

## Command words in three paths

A 358-instruction N64 geometry emitter builds three fixed command fields in a loop nested inside a call-heavy loop.
The target loads each constant into `t1` where it uses the value. The 80-point candidate had exact instruction
positions, frame, and branch-delay slots, with case-local constants in `v0` or `v1`.

Initialize each constant in its own ordinary integer local at function entry. Replace the literal on the existing
assignment's right-hand side with that local. This preserves the original destination, assignment scope, and consumer.

```c
/* Function entry */
unsigned fixed_word = EXAMPLE_WORD;

/* Original site in the loop */
do { work_word = fixed_word; } while (0);
*command = work_word;
```

The app's linked judge measured 80 → 65, 65, and 70 for the three sites independently. Applying all three changes
together scored 40 and fixed eight register operands. The judge also gave 40 when direct uses replaced the original
intermediate assignments in this case. The assignment-preserving variant needs no assumptions about later uses of
the original scratch local.

## Controls

Declaring the new locals `const` gave 80 with byte-identical output to the baseline. A declaration immediately
before the inner loop moved loads and made the score worse. Removing the one-shot scopes from the case-local
literal assignments produced the same instructions as the 80-point baseline.

The final exact match used the same compiler and flags. The remaining changes concerned the texture count join and
signed link arithmetic. The 80 → 40 replay isolates the immediate placement on one function and is independent of
those later edits. The target uses `t1` at the same sites where reload materializes the literals from the wider
scope in the improved candidate. In a different function, check whether the constants still materialize at use
sites or take registers through the loop.
