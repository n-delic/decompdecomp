---
title: Reusing the base red halfword in the overlay
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-17
---

A projected draw arm finished reading its base red halfword before
an overlay decoded a new red value. The overlay could reuse the
base halfword and keep the same RGB565 mask and packed output
expression. The red values in the other arms were initialized before
use, including assignments inside a single-iteration wrapper.

With `-G0 -mips3 -O2 -mgas -meb -mhard-float`, independent linking
measured 31,783 before the reuse and 31,477 after it. The edit
restored the arithmetic shift and a neighboring green reload.
Reusing blue at the same time scored 50,204.
