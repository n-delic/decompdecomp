---
title: SN64 keeps a post-call field reload in a fresh local
kind: function
compiler: SN64 GCC 2.8.1
evidence: observation
date: 2026-12-11
---

An N64 record updater reads a base word before a helper call. After the
call the target reads a halfword guard and reloads that base word from the
saved record pointer before testing the guard. On a successful comparison,
it adds a shifted argument to the reloaded word and stores the sum.

All variants below were linked against the same target with SN64 GCC 2.8.1
and `-G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64`.

| Source change | Score |
| --- | ---: |
| Read the word inside the guarded store expression | 65 |
| Remove the nested one-shot wrappers only | 65 |
| Use a fresh local inside the guard | 210 |
| Reload before the guard into the pre-call local | 655 |
| Reload before the guard into a fresh local, then add shift first | 5 |
| Reload before the guard into a fresh local, then add base first | 0 |

The target's unconditional word load is required before proposing an eager
reread because it adds an access on the source guard's false edge. Retain
the post-call load and its address. The helper can modify the record
through an alias, so the pre-call word can differ. Separating the
locals may steer allocation and scheduling, while the measured linked bytes
establish the effect on this one function.
