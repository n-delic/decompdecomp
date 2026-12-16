---
title: Reusing a projected green halfword across switch arms
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-16
---

A renderer decoded RGB565 green into a private unsigned halfword in one switch arm. Other arms already used a function-local halfword for the same channel. Both paths through the first arm wrote green before reading it, and the function-local carrier was unused there. Replacing the arm's private binding with that carrier preserved the value and kept the arms independent.

With SN64 GCC 2.7.2 as0001 and `-G0 -mips3 -O2 -mgas -meb -mhard-float`, the linked score changed from 43,331 to 43,326. Both candidates emitted 11,829 instructions with a `0x1D8` frame. The change swapped two register assignments in another arm and recovered the target register on a single halfword store. The target still spilled the green value to the stack elsewhere.
