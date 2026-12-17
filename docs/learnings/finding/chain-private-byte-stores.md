---
title: Chaining four independent byte stores
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-17
---

A fallback arm wrote the same byte literal to two scalar locals and
two fields of distinct local single-byte records. Each object was
private to the function. Chaining the four targets in their original
textual order reversed the store order while preserving every value.

With `-G0 -mips3 -O2 -mgas -meb -mhard-float`, independent linking
measured 32,921 for separate stores and for a chain that preserved the
original store order. The reversed-store chain scored 32,918. It
restored the target register for the literal while exchanging two
stack-byte store offsets in the aligned output.
