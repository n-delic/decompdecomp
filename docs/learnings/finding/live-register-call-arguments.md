---
title: A call's missing trailing arguments live in registers nothing sets before the jal
kind: finding
compiler: SN64 GCC 2.8.1 (sn-n64-281) -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: controlled
date: 2026-12-14
---

What the function (or case) looked like and the exact compiler and flags:

An 83-instruction N64 list builder (two loops and a guard append bytes to an output list, then `*count = n;` and a
call to a sorter), SN64 GCC 2.8.1 with the flags above. The saved best was 100 with only register rows: the target
copies the second parameter (`addu $t3, $a1, $zero`) and keeps the count in `$a1`; ours kept the parameter in `$a1` and
the count in `$t0`. The draft called the sorter as `f(arg0)` because m2c reads arity from the registers set just before
the `jal`, and the target sets none: the count is already in `$a1` (stored to `*count` in the delay slot) and the list
pointer is the untouched third parameter in `$a2`. The callee's assembly reads `$a1` as a loop bound and `$a2` as the
list before writing them.

The source change, and the measured result before and after (scores, the judge used):

`f(arg0)` -> `f(arg0, n, out)` (fast_judge, the app's judge): 100 -> 150 alone (the saved best also copied `out` into a
search-made `out_late` local); with `out_late`'s use read as `out` 40; with the search's `do { } while (0)` fences opened
(`scaffold_strip::plain`) 0, recorded by the app. Why: global.c's `prune_preferences` keeps a register out of an
allocno's first choice when a lower-priority conflicting allocno prefers it (the parameter's copy prefers `$a1`), so
the count never took `$a1`; once the count is copied into `$a1` for the call it prefers `$a1` itself and takes it, and
the parameter moves to `$t3`.

decomp-repair `live_register_call_arguments` appends the arguments (a register never written before the call is the
caller's parameter of that position; a register a store right before the call or in its slot writes is the stored
identifier) and offers the combined children.

Failed experiments that would otherwise be repeated:

- Copying the pointer parameter into a local (`s32 *p = arg1;`) at the top: no change (195).
- A clean rewrite with typed records and natural `for` loops: 495; goto loops lose the hoisted table bases. Keep the
  `for (;;) { if (i < n) { ...; continue; } break; }` shape.
- `signatures.py` said every call agreed: the callee is unmatched and declared `s32 f();`, so nothing checked it.

What is controlled evidence and what is one function:

The register rule is read from the compile dumps (`;; 81 preferences: 5` on the parameter, the count avoiding it);
the match is one function.
