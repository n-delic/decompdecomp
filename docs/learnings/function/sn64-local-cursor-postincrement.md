---
title: SN64 private cursor post-increment before late publication
kind: function
compiler: SN64 GCC 2.8.1
evidence: observation
date: 2026-12-11
---

An N64 two-word packet writer captures the current packet pointer, stores
the first word and then the second, and publishes the next packet pointer
last. The target computes the next pointer before the stores and writes it
to the global in the return delay slot.

The linked comparisons used SN64 GCC 2.8.1 with
`-G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64`.

| Faithful source shape | Score |
| --- | ---: |
| Capture the packet and publish `packet + 1` after both stores | 185 |
| Compute `next = packet + 1` before the stores and publish `next` last | 185 |
| Capture with `packet = cursor++` on a private cursor and publish it last | 0 |

The inherited score-100 source published the cursor early and reversed the
two word stores. The target's memory order establishes the faithful starting
point for this comparison. The local post-increment changes the spelling of
the advance while keeping all three writes in the target order. The register
and delay-slot result was measured on one target.
