---
title: SN GCC guard and table index loaded through one global base
kind: function
compiler: SN GCC 2.8.1 (sn-n64-281) -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: controlled
date: 2026-12-11
---

A 29-instruction N64 routine reads a word to guard a table lookup and
loads a second word to compute the table index if the guard succeeds.
The target materializes one relocated base and uses displacements
`0x18` and `0x28` from that same register. The first result feeds
the zero branch. The second feeds the scaled address. The saved C
used the same field name for both roles and dereferenced the global
base before taking the second field.

These linked ROM-judge trials held the SN compiler profile fixed.

| Source shape | Score |
| --- | ---: |
| Saved draft | 470 |
| Use two distinct fields through the shared base, with a `do` fence around the table base assignment | 60 |
| Open that one-shot fence to a compound scope | 0 |
| Read the two declared scalar globals by name, with the `do` fence | 710 |
| Read the two declared scalar globals by name, with the compound scope | 800 |

The existing `one_shot_scope` repair reproduced the saved exact source
from the 60-point candidate. The standalone scalar reads used the
same linked addresses, but GCC materialized separate symbol addresses
and changed the branch displacement. In the shared-base form, replacing
the fence changed where the compiler scheduled the table base address
materialization. These scores measure one function.

The relocations and instruction operands establish the two machine
addresses and their roles. Reusing a register for nearby globals does
not establish the C object boundaries or effective types needed for a
typed aggregate view. Confirm that layout independently before applying
the cast and field rewrite. The scope repair already covers the measured
compiler-facing step once the source reads the right words.
