---
title: A local signed count can change an earlier branch delay slot
kind: finding
compiler: SN64 GCC 2.7.2 (sn-n64-272-0001) -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-11
---

An 813-instruction N64 HUD update had an extra byte-index mask in an early score guard's delay slot. The
original `blez` executes the following color call's argument move in its slot and skips to a common HUD
record calculation. The candidate instead copied the common calculation's mask into the slot, advanced
the target past the original mask, and left the argument move after the branch.

The late HUD calculation held a signed halfword count and a 44-byte row offset. The register-allocation
dump showed three references across 16 live instructions for each, with a mutual conflict. The count
received `a0` and the offset received `a1`, the reverse of the original. Moving the count's declaration
into a block after the offset computation kept its sole signed load, branch, decrement, and subsequent
call in their original order. The emitted offset and count switched to `a0` and `a1` respectively.
The earlier `blez` then used the original argument move in its slot and targeted the original mask.
The captures establish that the source scope changed both the hard allocation and the selected delay
instruction. They do not instrument the reorg resource query itself.

The isolated scope change scored 750 because removing the earlier copy exposed two still-missing
downstream masks. Combined with the independently verified first-circle index join, it improved the
live score from 570 to 430 and restored the original frame, early guard and first-circle instructions.
Moving an alias of the outgoing argument before the guard, writing the score guard as an explicit
nonpositive exit, and placing that exit's pure join computation in a cold block all left the misplaced
delay mask unchanged in their respective controls.

A second guard near the loop latch had the same copy symptom but needed a different source change.
Its skip-reset edge cloned the next-index mask and advanced the destination by one instruction. At the
common latch, capturing the actual signed loop bound in a local before the pure low-byte projection
made the bound load lead the block. The emitted timer branch regained its original destination and
`nop` delay slot, with the literal zero store and both byte observations intact. The live score
improved from 230 to 80 at the original 813 instructions. The bound load and the mask still occur in
the opposite order from the original, and four sign-correction register operands differ, so this
remains a partial match. A word reset predicate retained the clone and made the guard annulling, while
splitting the same latch projection across its two incoming paths and using a real loop `continue`
also retained the clone.

The measurements are original-profile live scores and comparisons of linked words. See the
[existing delay-slot finding](reorg-use-of-slot-copy-makes-target-live.md) for a case where a
debugger trace proves the reorg liveness mechanism. The two guards here show why it helps to compare
the destination block's allocated registers and first eligible instruction before changing the
source spelling of the branch.
