---
title: a guard that works and returns inside an arm is an if/else, and its reporting arm comes first
kind: function
compiler: sn-n64-272-0006 (SN GCC 2.7.2) -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

A 156-instruction N64 routine that fills a save record, sums its bytes and writes it to a controller pak. The app's best was
4665 under another build; the same source is 1555 under build 0006.

The source change, and the measured result before and after (scores, the judge used):

Judged with the app's judge, each row the finished source with one thing undone:

| undone | score |
|---|---|
| `if (r != 0) { report(r); } else { done = 1; return; }` as `if (r == 0) { done = 1; return; } report(r);` | 320 |
| the same, and `sum = 0;` before the byte pointer is set | 380 |
| `sum = 0;` before the byte pointer is set, alone | 60 |
| build 0004 instead of 0006 | 5050 |

- In the target the inner test is `beqz $r, .Lleave; lui $a0, %hi(MSG); j .Lreport; addiu $a0, $a0, %lo(MSG)`: the
  reporting arm is laid out first and jumps to the call it shares with the outer `else`. A `bnez` there with the leaving
  arm first is the early-return spelling.

From the app's saved source, library steps alone now reach 0: 1555 -> 1100 (new rule `early_leave_arm_else`,
decomp-repair#3928) -> 85 (`member_store_declaration_order`) -> 25 (`statement_slide`) -> 5 (`call_into_arms`) -> 0
(`narrow_widening`).

Failed experiments that would otherwise be repeated:

- Inverting the outer test instead (`branch_orientation`): 730 from 320.
- A search over the other families from 320 found only a loop-weight scope at 55, which is scaffolding.

What is controlled evidence and what is one function:

One function. The rows are single edits undone from the matched source.
