---
title: Interleaving two RGB565 decodes
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-17
---

A projected overlay decoded two packed RGB565 values into six
independent local halfwords. In the best of three reordered forms,
the second red and green assignments came first, the first red and
green assignments followed, and the two blue assignments came last
in second-then-first order. The packed inputs had already been read.

With `-G0 -mips3 -O2 -mgas -meb -mhard-float`, independent linking
measured 32,664 for the original sequence and 32,585 for the
interleaved form. It restored the ordering of two masks and a nearby
stack store. Moving the entire second decode ahead of the first
scored 32,769. Moving only the second red and green pair ahead of the
first scored 32,730.
