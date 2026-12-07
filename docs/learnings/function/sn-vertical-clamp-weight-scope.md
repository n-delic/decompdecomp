---
title: Retain the wide vertical coordinate and scope three clamp assignments
kind: function
compiler: SN GCC 2.7.2
evidence: verified
date: 2026-12-05
---

A 249-instruction N64 fill routine packed clamped horizontal and vertical coordinates into the first word of a graphics command. The saved score was 50 under `sn-n64-272-0001 -G0 -mips3 -O1 -mgas -meb -mhard-float`. A rewritten command block with a signed halfword vertical coordinate scored 20. It put the common command bits in the target register, but the masked vertical shift still differed.

The exact source used a signed word vertical coordinate. It added two nested one-shot `do { } while (0)` scopes around each of three existing statements. Those were the assignment of the command bits in the negative horizontal arm and the stores in the upper and lower out-of-range vertical arms. The ordinary in-range store retained its existing spelling. The linked score reached 0 under the same compiler profile, with the same values written on each branch.

The nested scopes are source scaffolding. Their apparent effect on register priority is a hypothesis from this case. The existing default-clamp scope family wraps a separate unconditional initializer before its conditional overwrite. It does not provide this coordinated three-arm edit.
