---
title: SN 2.8.1 heap allocator: m2c's goto loop and split align-up assignment
kind: function
compiler: sn-n64-281 -G0 -mips3 -O2
evidence: verified
date: 2026-12-14
---

What the function (or case) looked like and the exact compiler and flags:

An N64 bowling game's 76-instruction heap allocator: walk a free-list of `{base, next, -, size}` nodes, round the
candidate address down to an alignment mask (with a special case for 256-byte alignment that rounds up when the block
straddles a boundary), fill a block record and link it, or release the record and report failure. The function's
saved profile was KMC GCC 2.7.2 (`-G0 -mips3 -mgp32 -mfp32 -O2`); it is SN GCC 2.8.1 `-G0 -mips3 -O2`.
Clues for SN: the failure path's `lui $v1, %hi(D_8009DB00); sw $v0, %lo(...)($v1)` (KMC writes the store through
`lui $at`) and one `lui $s0, %hi(D_8009C898)` kept in a saved register for two later loads.

The source change, and the measured result before and after (scores, the judge used):

fast_judge (the app's judge-worker), then the app's `compiler_experiments` trial (EXACT) and `suggest`:
- saved best under its KMC profile: 415; the same source under SN 2.8.1: 480.
- m2c's rotated goto loop (`if (c) { loop: ...; if (lt) { p = p->next; if (!c) goto out; goto loop; } goto found; }`)
  written as `while (c) { ...; if (!lt) goto found; p = p->next; }`: 110 (decomp-repair `goto_backward_loop`).
- m2c's split `{ a = (t & mask); } a -= size;` written as one assignment `a = (t & mask) - size;`: 0. Split, the
  masked value is computed straight into `a`'s register (`and $a2; subu $a2,$a2`); folded, it goes through a
  scratch (`and $v0; subu $a2,$v0`) as in the target. The fold alone, before the loop rewrite, is worse (480 -> 600).
  New decomp-repair family `split_assign_compound_fold` emits the fold and the loop-then-fold combined child.

Failed experiments that would otherwise be repeated:

- Moving m2c's success block back inside the `if (b != NULL)` changes nothing once the loop is a `while`.
- The `-mcpu=r4600` KMC trial (385) is a dead end: the compiler is SN.

What is controlled evidence and what is one function:

One function, judged exact in the app. The register rule (a value assigned and then compound-updated in a second
statement keeps the intermediate in the variable's own register) is what GCC's expand does for two statements; it
is not specific to SN.
