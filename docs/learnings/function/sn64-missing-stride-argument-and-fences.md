---
title: SN64 restores a stride argument before opening nested call scopes
kind: function
compiler: SN64 GCC 2.8.1
evidence: observation
date: 2026-12-11
---

An N64 caller receives a buffer from one helper and passes it to a second
helper with a count and a constant stride. The target sets the third
argument register to `0x28` immediately before the second call. The
callee uses that incoming register to advance its pointer each iteration.

The inherited two-argument source scored 100. Opening its scopes while
leaving the argument absent scored 584 in the original match investigation.
The target setup and the callee's use establish the missing argument
independently of either score.

Four registry-generated sources were linked against the same target using
SN64 GCC 2.8.1 with `-G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64`.

| Registry edit | Remaining one-shot call wrappers | Score |
| --- | ---: | ---: |
| `target_call_arity` adds the verified argument and updates the declaration | 3 | 120 |
| `one_shot_scope` converts a wrapper to a plain compound statement | 2 | 120 |
| `one_shot_scope` converts a second wrapper | 1 | 120 |
| `one_shot_scope` converts the last wrapper | 0 | 0 |

The first three generated sources compile to identical instructions. Each
scope conversion leaves the direct call and the corrected arguments
unchanged, so retaining equal-score intermediate sources lets the
existing repairs reproduce the byte-identical last result.
