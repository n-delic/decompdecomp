---
title: A call wrapper and signed height delta in an N64 object switch
kind: function
compiler: sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-12
---

An 829-instruction object switch used SN64 GCC 2.7.2 build 0001 and ASN64 2.56, with the flags above. The preserved tools ran through local ARM64 wrappers. A separate score-280 control reproduced the allocated sections, symbols and relocations of the ordinary judge object. The RTL capture preserved that same object output. The normal ROM linker and scorer evaluated all candidates against the original bytes.

Removing an inherited single-iteration wrapper around two sequential calls lowered the linked score from 160 to 20. Both calls kept their arguments and order. The second call's argument move shifted before an independent stack read, and two loop-live base pointers exchanged saved registers, restoring 16 register rows. The wrapped RTL showed a phony loop and the late argument move already in the first scheduler pass. The source comparison establishes the wrapper's effect on this function. The trace does not isolate every allocator heuristic responsible for the register exchange.

The remaining four differences came from a height check. An earlier guard already used a signed local for an object's height minus the player's height. That value was dead when the later guard computed the object's height minus another actor's height. Assigning the later subtraction to the same local inside the existing short-circuit guard preserved both loads, their order and the signed and unsigned conversions. The subtraction then used the original register before the bias was applied in a different register. The score fell from 20 to zero. All 3,316 linked instruction bytes and the 13 relocated switch entries independently matched the original ROM.

A loop-live pointer rooted directly at the bounce-state field had earlier increased the private score from 2290 to 2615. It restored the relative bounce stores but displaced the other player base and introduced absolute loads in another arm. Deriving the bounce pointer from the real base used by that arm recovered the original offsets and reduced the score to 280. The displacement and register effects recorded here were measured in one function.
