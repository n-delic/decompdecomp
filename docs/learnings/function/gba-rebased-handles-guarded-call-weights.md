---
title: Two rebased GBA heap handles guarding a call, register rows closed only by edits together
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: controlled
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

A 70-instruction Thumb function of a GBA game (`old_agbcc -mthumb-interwork -O2`) rebases two pointers on one base
word (`if (p) p = *p + base;`), tests three words, a flag bit and a member, then calls and stores two fields. The
saved best scored 90, register rows only.

The source change, and the measured result before and after (scores, the judge used):

The app's judge, all register rows:

- table address and handle in one local (`p = (u16 *)ADDR; base = G; p = *(u16 **)p;`): 105;
- the base local reused to hold the compared member (`(base = s->f) != d->g`): makes the `ldr` of the member stop
  giving the handle an r1 preference (90 -> 20 with the loop weights);
- the dead bit 16 test on both rebases (decomp-repair `thumb_handle_resolve_bit16_guard`): 10, then 0;
- `do { } while (0)` loop weights around the first rebase, the whole guard, the last store and three deep around the
  byte store: global.c ranks by loop-weighted references, and these put the base in r1, the handle in r2, the
  parameter in r4 and the member address in r5.

decomp-repair `arm_rebased_handles_guarded_call` writes all of them as one child: 90 -> 0.

Failed experiments that would otherwise be repeated:

An inlined rebase helper (seeded or not, with and without the test) was 500 or worse; reversing the compare 95;
removing any one of the six weights left the score above 0.

What is controlled evidence and what is one function:

One function. The preference chain was read from global.c (`set_preference` looks through a MEM). The weights and the
dead test are scaffolding, not the game's C.
