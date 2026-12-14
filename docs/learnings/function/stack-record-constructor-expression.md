---
title: Scratch-record member stores are a constructor expression; ra save waits for the BLK copy
kind: function
compiler: sn-n64-281 -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: verified
date: 2026-12-14
---

What the function (or case) looked like and the exact compiler and flags:

A 70-instruction N64 setup function (SN 2.8.1, the flags above) builds two 8-byte records of four halfwords on the
stack, copies each with `lwl/lwr` + `swl/swr` (a `movstrsi` block move), and passes their addresses to two calls. Two
hand-offs had stalled at 60: every instruction right except `sw $ra,0x2c($sp)`, which the target puts just before the
first record store (`sh $v0,0x1c($sp)`) and the candidate four rows later.

Why (sched.c, gcc-2.8.1 source; SN's own build has no source, so the exact rule for SN is a hypothesis that the
measurements below agree with): sched2 schedules the block backwards and the prologue's `sw $ra` only becomes ready
once every insn that depends on it is scheduled. The BLKmode copy depends on every earlier store (`memrefs_conflict_p`
treats a size-0 reference as conflicting), so `sw $ra` may float down to the copy, and a store-unit insn wins ties on
`potential_hazard`. Statement order inside the stores changes nothing (576-order grid: all 60).

The source change, and the measured result before and after (scores, the judge used):

- Member stores into a scratch record then `dst = scratch;` (both runs): 60 (fast_judge, the app's judge-worker).
- Each run written as a GCC constructor expression on a flat `typedef struct { s16 x, y, w, h; } Rect;`:
  `sp10 = (Rect){0, 0, W, H}; sp18 = (Rect){0, H - 0x50, W, 0x50};`: 8 (`sw $ra` right; the first temp one record up,
  `0x20` for `0x18`).
- The second destination declared in a block opened at its literal (`{ Rect sp18; sp18 = (Rect){...}; ... }`): 0,
  confirmed by the app (`compile_and_diff`, byte-identical). An initializer in that block
  (`Rect sp18 = (Rect){...};`) is 0 too.

Failed experiments that would otherwise be repeated:

- Constructor expressions on the nested type the saved best used (`WordBlock8` of `WordPair` of `s16 half[2]`): 1500 to
  3300, GCC clears the temp with `memset` first. Use a flat record.
- A scratch `Rect t` filled and copied (`sp10 = t; ... sp18 = t;`), in one scope or two: 68.
- Every `-mcpu` value, `-mips2`, `-mno-memcpy`, `-fno-schedule-insns2` (400), other SN and GCC toolchains: no help.
- `prove_chain --families all --max-judged 0` (1335 children): nothing below 60.

What is controlled evidence and what is one function:

One function. The decomp-repair family `stack_record_literal` (RetroReversing/decomp-repair#3210) offers both literals and the scoped destination as one
child; its unit test replays this function's shape.
