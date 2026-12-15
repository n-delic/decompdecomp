---
title: weight paired blue decodes before shade scaling
kind: finding
compiler: SN Systems GCC 2.7.2 (as0001), -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-15
---

Two projected triangle arms decoded RGB565 into a shared blue
halfword just before checking whether the shades needed scaling.
Wrapping the two blue assignments in single-iteration
`do { ... } while (0)` blocks moved the low-five-bit mask to the
target position in both arms and reduced the linked score from
52,024 to 51,769. The app recorded the result with the same
0x1C8 stack frame.

Each block still executes its assignment once. The wrappers are
scaffolding for register allocation. The working hypothesis is
that GCC's loop-depth weighting raises the priority of the
shared halfword's references. Applying the same treatment to
the native arms or to the three projected quad arms raised the
score.

The repair groups blue decodes into the same local at the
beginning of the same scaling phase in separate switch arms.
The linked result was observed on one renderer.
