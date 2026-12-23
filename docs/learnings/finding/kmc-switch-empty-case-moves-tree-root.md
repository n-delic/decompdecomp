---
title: a case that only breaks moves the root of GCC's switch compare tree (KMC GCC 2.7.2)
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-23
---

A state machine in an N64 racing game: `if (f > 0.0f && state < 4) switch (state) {0,1,2} else switch (state) {3,4,5}`.
GCC roots the three-case tree of the second switch at case 4; the target tested 3 first (`beq v1,3; slti v1,4;
bnez END; beq v1,4; beq v1,5`).

Adding `case 2: break;` above case 3 (which emits no code of its own) gave the target's tree: 650 -> 0 (app judge).
`case 0: break;` did too; `case 0: case 1: case 2: break;` and `case 1: case 2: break;` scored 1700 and 1765.

Failed: writing the state 3 test as `if (state == 3) ... else if (state >= 4) switch {4,5}` puts its body among the
dispatch branches (880). The m2c goto ladder stalls in the thousands under any profile.

The rewrite is decomp-repair's rule `switch_empty_case_below_first`. One function: controlled only for this shape.
