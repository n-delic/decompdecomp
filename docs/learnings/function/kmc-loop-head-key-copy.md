---
title: A search key copied into a word local at the loop's head (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags: a 63-instruction N64 table dispatch.
A halfword key is read into `$a1`; the loop's preheader, after the entry test, copies it to `$a3`, which the
compare and the later callback use. KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2 -g`, app judge.

The source change, and the measured result before and after (scores, the judge used): a second `s32` local set from
the key as the first statement of the `for` body, used by the compare and the call: 115 -> 0 (from a `u16` key,
160 -> 0). The library rule `loop_head_key_copy` writes it.

Failed experiments that would otherwise be repeated: the same copy made before the loop (115), a `(u16)` cast on the
key in the compare (260), a static inline search function (1658), a guarded `do`/`while` for the `for` (3245).

What is controlled evidence and what is one function: one function; the rows above are single edits judged on it.
