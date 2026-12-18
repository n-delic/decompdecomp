---
title: Exchange the first mirrored and final scalar alpha defaults
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-18
---

A projected draw assigned the same alpha default to several
independent locals before reserving a packet. Moving the first
vertex's value and byte mirror ahead of the fourth vertex's
assignment preserved the intervening reset and other writes.

With `sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float`,
the full linked score improved from 28,678 to 28,668 with the
first packet branch changed. In a separate candidate with the
target's stack-frame size, applying the same order in both
packet branches improved 30,547 to 30,535. Both measurements
are full linked observations from one function.
