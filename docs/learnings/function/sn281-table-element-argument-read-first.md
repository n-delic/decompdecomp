---
title: sn281 table element argument read first
kind: function
compiler: sn-n64-281 -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: observation
date: 2026-12-14
---

What the function (or case) looked like and the exact compiler and flags:

A 15-instruction N64 leaf (SN 2.8.1, `-G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64`) that passes a
string and one element of a global word table, indexed by another global, to a callee. Its extent began one word
early: a stray `0x0D000800` (`jal 0x84002000`, outside RAM, before the `$ra` save) sat between the previous
function's `jr $ra` slot and the real entry, and the only reference to it (a function pointer in the next function)
names `+4`. Every saved attempt scored 460 or worse against that extent and earlier agents only left boundary notes.
`propose_change trim_start end=0x8002B2F0 apply=true` (after a compile and a release: the app refuses a boundary
change while the function is claimed) renamed it to the real entry.

The source change, and the measured result before and after (scores, the judge used):

- `f(S, T[I]);` scored 280 (fast_judge): the string's `lui $a0` came first, then the table's `lui`/`lw`.
- `s32 x = T[I]; f(S, x);` scored 0 (fast_judge, then the app's compile_and_diff: byte-identical).
- `s32 *t = T; f(S, t[I]);` 60 (the table's `addiu` moves above the index `lui`); `s32 *t = &T[I]; f(S, *t);` 240.
- The pinned library reached 0 only in three steps (`element_index_first` 250, `address_temporary` 240,
  `temporary_hoist` 0); `temporary_hoist` alone gives nothing, since it never hoists a load out of a statement
  holding a call. The new decomp-repair family `call_arg_load_hoist` writes the 0 child in one step.

Failed experiments that would otherwise be repeated:

The base-pointer and element-pointer locals above (60, 240).

What is controlled evidence and what is one function:

One function. The ordering effect (an argument read into a local before the call is scheduled ahead of the other
arguments' address builds) is a hypothesis from this one case, not confirmed in the compiler source.
