---
title: Reschedule texture reads between scratch halfword writes
kind: finding
compiler: sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-15
---

A projected overlay decoded its first four texture bytes between writes
to separate halfwords of the scratch record. Each read multiplied an
unsigned byte by 16 and assigned the result to a separate local scalar.

Moving the first read after bytes 1 and 2 reduced the isolated linked
score from 58894 to 58734. Moving it after byte 1 alone scored 58914.
Both scratch write groups kept their original positions.

The projected texture repair checks the byte order, the scratch write
pattern, the field macro, and the independent scalar destinations.
