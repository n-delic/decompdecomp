---
title: A loop minimum stores the current signed halfword
kind: function
compiler: SN GCC 2.7.2 (sn-n64-272-0001), -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: controlled
date: 2026-12-05
---

An 85-instruction N64 routine walks a table through halfword links. Its saved C initializes the
signed current link from an entry snapshot and reloads the current link on every iteration.
The minimum check compares the current link. The store within that check still uses the
entry snapshot.

The target loads the existing minimum with `lh`, compares the sign-extended current link with
`slt`, and conditionally writes the same minimum with `sh`. Later in the loop it reloads
the `sh` source register with `lhu`. The backedge delay slot completes a sign extension
into the exact register that supplies the next comparison. Both values survive from the delay slot to
the comparison.

In the saved candidate, replace only the minimum store's right-hand side:

```c
if (current < minimum) {
    minimum = current;
}
```

The isolated linked-byte judge measured 140 for the archived input and 0 for the generated
candidate under the compiler profile above. The entry snapshot still initializes the current
link. The live app recorded the function matched.

The `target_loop_minimum_carrier` repair requires this target instruction evidence before
offering the replacement. Its synthetic negative tests cover a missing or mismatched store
symbol, a different reload register, a forward branch, and intervening register clobbers.
The score change was measured on one function.
