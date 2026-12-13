---
title: SN GCC 2.7.2 changes packed color scheduling through field pointers
kind: finding
compiler: SN GCC 2.7.2 (sn-n64-272-0001) -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-13
---

A native vertex path composed blue and alpha into one signed halfword and red and green into another. Its two stores used separate blocks with a word temporary for the shifted high component.

An inline helper received the two destination field addresses and the original component values with their C widths. It wrote blue and alpha first, then red and green, as before. The project judge saved 65,680 from 65,786 and the linked previews scored 65,606 → 65,500. Both builds emitted 11,789 instructions with a 0x190-byte frame. All 378 exact rotation accesses were retained. [Measured projection workspace](sn64-measured-projection-workspace.md)
