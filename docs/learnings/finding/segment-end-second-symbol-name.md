---
title: segment end second symbol name
kind: finding
compiler: gcc-2.7.2-kmc -O2 -g
evidence: verified
date: 2026-12-23
---

A 72-instruction N64 boot loader of three ROM segments, `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g` (a per-function
profile, as its matched neighbours): each segment is `size = end - start`, an allocation and a copy, and each segment
ends where the next starts. The target builds each shared address twice (`lui`/`addiu` into `$v0` for the end, again
into `$s0` for the next start), where one spelling keeps it in a saved register across the calls.

The source change: the end written by the address's other name, `(s32) D_00XXXXXX - (s32) D_YYYYYY` beside `D_XXXXXX`
for the next start (two linker symbols at one address, as a linker script's segment end and next start). 1412 -> 0, the
app's judge. decomp-repair `rom_address_difference_second_name` offers it; `data_difference_second_name` is the form
with a code symbol subtracted.

Failed experiments: one start pointer local reused for all three segments (1732); the default flags without `-g`
(1572 for the one-spelling source).

What is controlled evidence and what is one function: one function. The exact bytes are the judge's; that the source
had two linker symbols is an inference from the two address loads. See also
`address-difference-split-segment-loader.md`, where `size = end; size -= start;` served the same purpose at `-O1`.
