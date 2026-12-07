---
title: Keep two loaded bytes and four independent signed stride roles
kind: function
compiler: SN GCC 2.7.2
evidence: verified
date: 2026-12-05
---

An N64 ordering pass loaded two adjacent bytes and scaled each twice for record comparisons. It also stored the original first byte on the swap path. The target held that byte in the same register from its load to the store, and loaded the second byte before either stride calculation.

The exact profile was `sn-n64-272-0001 -G0 -mips3 -O1 -mgas -meb -mhard-float`. Widening the second byte carrier and writing each multiplication through its own signed halfword local reduced the linked score from 550 to 135. The next experiment removed a redundant alias for the first byte, including its use on the swap path, and scored 35. Removing the second byte load's one-shot wrapper produced score 0. The remaining wrappers stayed in place.

The Rust-only `paired_byte_stride_roles` family independently reproduced 0 from both archived sources at 550 and 135. It preserves the unsigned conversion explicitly when widening an existing byte carrier. The proposal requires paired target byte loads, the corresponding shift/add stride, and a direct store from the first byte register. The compiler mechanism behind the source scheduling response remains a hypothesis.
