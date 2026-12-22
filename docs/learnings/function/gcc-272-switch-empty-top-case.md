---
title: A 0/1 switch with an empty third case, and a member load above the guard (GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -O2 -g
evidence: verified
date: 2026-12-22
---

A 75-instruction N64 draw routine, `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g` (its profile was `-O2`; the
matched neighbours use `-g`). The target dispatches on a signed halfword with `beq v, 1; slti v, 2; beqz end;
bnez v, end` and lays case 0's arm out first, and loads a record member (`lw $s0, 0x5C($s1)`) just before the branch
of the guard around the whole body.

Judged by the app, from the saved best (570 at `-O2`, 410 with `-g`):

- the member load written before the guard: 200;
- m2c's `if (v != 1) { if (v == 0) .. } else ..` written `switch (v) { case 0: ..; break; case 1: ..; break;
  case 2: break; }`: 0 (alone, without the load moved: 210).

Failed: the two-case switch (660: a linear `beq` pair), a `default: break;` in place of `case 2:` (660). `case 2:`
with or without an extra `default:` is exact.

One function. Rules: `zero_one_empty_top_case_switch`, `guard_member_load_before_branch` (decomp-repair).
