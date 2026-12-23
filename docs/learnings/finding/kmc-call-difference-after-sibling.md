---
title: a difference from a call's result taken after its sibling's needs the result in its own local
kind: finding
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-23
---

A 94-instruction surface-normal function samples a height three times and takes two differences from the first after
the last `jal`: `sub.s $f20,$f20,$f24` (second minus first), then `sub.s $f0,$f0,$f24` (third minus first).

`a = f(..) - s; b = c - s;` compiles the two subtractions the other way round (judge 10, two register rows).
`a = f(..); b = c - s; a -= s;` scored 40. `t = f(..); b = c - s; a = t - s;` judged 0.

Also needed on the way: `setVec3` called with float literals through an `f32` prototype (`mtc1 $zero; mfc1 $a1`), and two
floats 8 bytes apart written through one base address that is then passed to a call (`symbol_address_local`).

decomp-repair rule `call_difference_after_sibling_difference` makes the split. Controlled evidence: one function.
