---
title: exchange native green with an earlier scalar S
kind: finding
compiler: SN Systems GCC 2.7.2 (as0001), -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-15
---

A native rendering arm decoded a texture S coordinate from the
high byte of an unsigned halfword, multiplied by sixteen. It
decoded RGB565 green later. The scalar S store at byte offset eight
also preceded the packed red and green store. Both values fit in
the signed halfword carriers.

Exchanging the two carriers in this arm retained the value of each
store. The linked judge score fell from 52,026 to 52,024 and the
frame remained 0x1C8. The application recorded the new score.

The repair checks the unsigned texture input, the scalar S store
and packed green store, and separately initialized lifetimes. The
linked result was observed on one renderer.
