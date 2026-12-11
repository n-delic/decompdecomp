---
title: SN64 returns a pre-call null pointer on the bypass path
kind: function
compiler: SN64 GCC 2.8.1
evidence: observation
date: 2026-12-11
---

An N64 caller acquires a record, returns a cached pointer if available,
and otherwise creates the pointer. The target clears a saved register
before the initial call. If the call returns null, the branch delay slot
copies that saved zero to the return register and the function exits.
The nonnull path establishes the result before reading it.

The inherited C had a score of 120 and left the returned pointer
uninitialized when the initial call returned null. The following faithful
controls were linked against the same target using SN64 GCC 2.8.1 with
`-G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64`.

| Source change | Score |
| --- | ---: |
| Initialize only the return pointer before the call | 0 |
| Also open the one-shot scope around a dead copy's initialization | 0 |
| Remove the unused pointer and copies | 0 |

The exact score requires only the entry initialization. The target
register and branch evidence establishes the null fallback on this
function. Other uninitialized pointer returns require their own
target evidence before adding a null default.
