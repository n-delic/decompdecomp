---
title: SN GCC shares a global slot address captured before a loop
kind: function
compiler: sn-n64-272-0001 -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-05
---

An N64 message loop builds graphics commands from a group of global
slots. The saved score of 670 was reduced to 40 by earlier changes.
The remaining differences involved materializing the same slot address
at different times.

The exact source captures that address in the existing cursor
initializer, using a GNU statement expression that yields the original
cursor address. The capture reads no memory. All 15 existing address
expressions use the same local, with the original offsets and access
types. Direct reads of the global pointer value and the separately
spelled volatile reads still occur at their original uses.

Controls that captured the address early without rewriting the access
sites scored 836–846. Rewriting 14 of the 15 sites scored 250. The
remaining direct address generated another high-half load and displaced
the jump table. The app verified score 0 across 617 linked instructions
after all 15 sites used the same address. The effective compiler profile
was unchanged.
