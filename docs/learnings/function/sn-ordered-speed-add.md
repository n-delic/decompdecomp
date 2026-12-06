---
title: SN GCC orders the add operands before a signed speed cap
kind: function
compiler: sn-n64-272-0001 -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-05
---

An N64 update derives a step from a shifted word, reads the current
speed, stores their sum and caps the result using a signed comparison.
The target's add instruction takes the step before the loaded speed.

Reshaping existing Boolean temporaries and their scopes moved the
linked score from 385 through 180. Separately staging the speed step,
halfword and angle scratch operations brought it to 25 under the same
profile. The final source shares a local for both existing mask
calculations and uses two nested one-shot scopes on its Boolean
conversion. It writes the speed sum as the unsigned step minus the
unsigned negation of the prior speed, then casts the result to a signed
word for the original cap. The app verified 0.

In the isolated replay, changing the arithmetic alone scored 20.
Changing only the Boolean carrier and scopes scored 5, and a direct
unsigned sum alongside that Boolean change also scored 5. Applying
both exact changes linked at 0. Unsigned subtraction keeps the same
word bits for every defined signed sum. The Rust repair reproduces
the arithmetic change when the target shows the same load, step-first
add, writeback and signed cap. Its emitted source exactly matched
the independently replayed C.
