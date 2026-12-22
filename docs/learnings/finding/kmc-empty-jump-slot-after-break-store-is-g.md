---
title: a store before a j with an empty delay slot (a loop's break) means -g (KMC GCC 2.7.2)
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-22
---

A 56-instruction N64 pool initialiser (one function). The target's loop exit is `sw $zero, flag; j after_loop; nop`.
Without `-g` the store goes into the jump's delay slot (`j; sw`), one instruction short, whatever the spelling (a
`volatile` flag changes nothing). `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2`, the app's judge:

- plain source (`for (i = 0; i < n; i++) { if (a[i] == 0) { flag = 0; break; } }`): 300 without `-g`, 0 with it.
- m2c draft: 776 without `-g` and 776 with it, so `-g` alone looks neutral. With `-g`, library families reach 0 from the
  draft (`branch_orientation` 246, `guard_counter_compare` 3, `frame_gap_scaffold` 0).

The fix: when the target leaves a `j`'s slot empty after a store, add `-g` to the profile before tuning the source. The
300 against 0 pair is a controlled result (only the flag differs); how often the mark appears is not measured.
