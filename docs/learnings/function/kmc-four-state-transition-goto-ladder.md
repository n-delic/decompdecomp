---
title: kmc four state transition goto ladder
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-23
---

An N64 object's four-state transition (idle, easing in, held, fading), 134 instructions, stepped forward while
the owner's speed is positive and back otherwise. gcc-2.7.2-kmc `-G0 -mips3 -mgp32 -mfp32 -O2 -g`, as its matched
neighbours use.

The source change, and the measured result (app judge and fast_judge): m2c's draft 1650 under those flags.

- The reverse half drafted as `if (s != 2) { if (s >= 3) { if (s != 3) return; ... } } else { ... }` written as
  `if (s == 2) goto st2; if (s < 3) return; if (s == 3) goto st3; return;` with the `== 2` arm first: 200.
- Then `(u32) t < 3` for m2c's `(s32) t < 3` on the halfword state (`sltiu`): 0. The cast alone is 1730.
  decomp-repair rule `u16_load_compare_unsigned`.
- The two arms that step a float each need their own local; one shared local scores 15 (`$f4` for `$f2`).
- A call written in each arm is cross-jumped into one `jal`; no shared argument locals are needed.

Failed experiments: a `switch` on the field for either half (no `slti` in the compare tree, 200 for the reverse
half alone, 925 for both); swapping the reverse half's two arms only (1120).

What is controlled evidence and what is one function: all measured on this one function.
